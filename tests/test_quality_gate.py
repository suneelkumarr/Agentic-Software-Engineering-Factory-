"""DONE needs independent evidence: the agents, the gate and their order."""

import json
from dataclasses import replace

import pytest

from app.agents.developer import DeveloperAgent
from app.agents.registry import AgentRegistry
from app.agents.reviewer import ReviewerAgent, SecurityAgent
from app.models import (
    FakeModel,
    Independence,
    ModelConfigurationError,
    ModelUnavailableError,
)
from app.orchestrator.delivery import VerifiedDelivery
from app.orchestrator.engine import Orchestrator
from app.sandbox import LocalProcessBackend, SandboxUnavailableError
from app.schemas.task import TaskRequest, TaskStatus
from app.verification import AcceptanceRunner, CheckResult, QualityGate
from app.verification.gate import REQUIRED_CHECKS
from app.workspaces import LocalWorkspaceManager
from tests.support import GOOD_CODE, WRONG_CODE, FakeFactory, case


def deliver(tmp_path, factory, agents=None, **kwargs):
    registry = AgentRegistry()
    for agent in agents if agents is not None else factory.agents():
        registry.register(agent)
    return Orchestrator(
        registry,
        workspace_manager=LocalWorkspaceManager(tmp_path / "ws"),
        delivery=VerifiedDelivery(registry, **kwargs),
    ).execute(TaskRequest("Write an add function", "developer"))


def high(problem="Overflows", path="calc.py", severity="high"):
    return {"severity": severity, "path": path, "problem": problem}


def test_done_carries_the_evidence(tmp_path):
    factory = FakeFactory()
    record = deliver(tmp_path, factory)

    assert record.status == TaskStatus.DONE, record.error
    verification = record.output["verification"]
    assert verification["passed"] is True
    (last,) = verification["rounds"]
    assert [check["name"] for check in last["checks"]] == list(REQUIRED_CHECKS)
    assert len({check["code_digest"] for check in last["checks"]}) == 1
    assert last["checks"][0]["details"]["cases"][0]["observed"] == "returned 42"
    assert record.output["usage"] == {"input_tokens": 5, "output_tokens": 5}
    json.dumps(record.output)


def test_wrong_code_that_passes_its_own_tests_is_sent_back(tmp_path):
    factory = FakeFactory(developer=[WRONG_CODE, GOOD_CODE])
    record = deliver(tmp_path, factory)

    assert record.status == TaskStatus.DONE
    first, second = record.output["verification"]["rounds"]
    assert not first["passed"]
    # Reviews are not paid for until the acceptance tests pass.
    assert [check["name"] for check in first["checks"]] == ["acceptance_tests"]
    assert second["passed"]
    assert factory.calls("reviewer") == factory.calls("security") == 1

    history = factory.models["developer"].requests[1].messages
    assert [message.role for message in history] == ["user", "assistant", "user"]
    assert json.loads(history[1].content)["files"][0]["content"] == (
        WRONG_CODE["calc.py"]
    )
    assert "Observed: returned 5" in history[2].content
    assert "add returns the sum" in history[2].content


def test_each_agent_sees_only_what_it_needs(tmp_path):
    factory = FakeFactory(
        tester=[{"cases": [case(expression="add(70000, 3914)", expected="73914")]}],
        developer=[WRONG_CODE, GOOD_CODE],
    )
    deliver(tmp_path, factory)

    # The tester works from the requirements, not from the code.
    assert "return" not in factory.prompts("tester").replace("returns", "")
    # Nobody else learns what the hidden tests expect.
    for name in ("developer", "reviewer", "security"):
        assert "73914" not in factory.prompts(name)
    assert "def add" in factory.prompts("reviewer")


def test_failed_when_the_gate_never_passes(tmp_path):
    factory = FakeFactory(developer=[WRONG_CODE])
    record = deliver(tmp_path, factory, max_rounds=2)

    assert record.status == TaskStatus.FAILED
    assert record.error_type == "QualityGateError"
    assert "hidden test of AC1" in record.error
    assert factory.calls("developer") == 2
    assert record.output["verification"]["passed"] is False
    assert len(record.output["verification"]["rounds"]) == 2


@pytest.mark.parametrize(
    "scripts, problem",
    [
        ({"reviewer": [FakeFactory.review(met=False)]}, "AC1 is not met"),
        ({"reviewer": [FakeFactory.review(findings=[high()])]}, "Overflows"),
        ({"security": [{"summary": "x", "findings": [high("Injection")]}]}, "Injection"),
    ],
    ids=["unmet criterion", "review finding", "security finding"],
)
def test_a_blocking_review_stops_the_delivery(tmp_path, scripts, problem):
    factory = FakeFactory(**scripts)
    record = deliver(tmp_path, factory, max_rounds=2)

    assert record.status == TaskStatus.FAILED
    assert problem in record.error
    assert problem in factory.models["developer"].requests[1].messages[-1].content


def test_minor_findings_are_recorded_but_do_not_block(tmp_path):
    review = FakeFactory.review(findings=[high("Long name", severity="low")])
    record = deliver(tmp_path, FakeFactory(reviewer=[review]))

    assert record.status == TaskStatus.DONE
    checks = record.output["verification"]["rounds"][0]["checks"]
    assert checks[1]["details"]["findings"][0]["problem"] == "Long name"


@pytest.mark.parametrize(
    "answer",
    [
        "looks good to me",
        {"summary": "Fine", "findings": [], "criteria": []},
        FakeFactory.review(findings=[high(path="other.py")]),
        FakeFactory.review(findings=[high(severity="fine")]),
    ],
    ids=["prose", "criterion skipped", "unknown file", "unknown severity"],
)
def test_an_unusable_review_is_never_a_pass(tmp_path, answer):
    factory = FakeFactory(reviewer=[answer])
    record = deliver(tmp_path, factory)

    assert record.status == TaskStatus.FAILED
    assert record.error_type == "InvalidAnswerError"
    assert factory.calls("reviewer") == 3
    assert "rejected" in factory.prompts("reviewer")

    assert deliver(
        tmp_path / "2", FakeFactory(reviewer=[answer, FakeFactory.review()])
    ).status == TaskStatus.DONE


@pytest.mark.parametrize("role", ["requirements", "tester", "reviewer", "security"])
@pytest.mark.parametrize(
    "error, status, error_type",
    [
        (ModelConfigurationError("bad key"), TaskStatus.BLOCKED, None),
        (ModelUnavailableError("busy"), TaskStatus.FAILED, "AgentExecutionError"),
    ],
)
def test_a_check_that_cannot_run_is_never_a_pass(
    tmp_path, role, error, status, error_type
):
    record = deliver(tmp_path, FakeFactory(**{role: [error]}))

    assert (record.status, record.error_type) == (status, error_type)
    assert str(error) in record.error


@pytest.mark.parametrize("missing", ["requirements", "tester", "reviewer", "security"])
def test_blocked_before_any_model_call_without_every_role(tmp_path, missing):
    factory = FakeFactory()
    agents = [agent for agent in factory.agents() if agent.name != missing]
    record = deliver(tmp_path, factory, agents)

    assert record.status == TaskStatus.BLOCKED
    assert "Independent verification needs an agent" in record.error
    assert all(model.requests == [] for model in factory.models.values())


def test_blocked_before_any_model_call_without_a_sandbox(tmp_path):
    class Broken(LocalProcessBackend):
        def check_available(self):
            raise SandboxUnavailableError("Docker is not available.")

    factory = FakeFactory()
    record = deliver(
        tmp_path, factory, acceptance_runner=AcceptanceRunner(Broken())
    )

    assert record.status == TaskStatus.BLOCKED
    assert record.error == "Docker is not available."
    assert factory.calls("requirements") == 0


def test_code_writing_agents_are_blocked_without_a_delivery(tmp_path):
    registry = AgentRegistry()
    model = FakeModel([])
    registry.register(DeveloperAgent(model))
    record = Orchestrator(registry).execute(TaskRequest("Add", "developer"))

    assert record.status == TaskStatus.BLOCKED
    assert "no independent verification" in record.error
    assert model.requests == []


def test_a_coding_agent_cannot_be_its_own_judge(tmp_path):
    class SelfReviewer(DeveloperAgent):
        def __init__(self, model):
            super().__init__(model)
            manifest = self._manifest
            object.__setattr__(
                manifest,
                "capabilities",
                (*manifest.capabilities, "code_review"),
            )

    factory = FakeFactory()
    agents = [
        agent
        for agent in factory.agents()
        if agent.name not in ("developer", "reviewer")
    ]
    record = deliver(
        tmp_path, factory, [*agents, SelfReviewer(factory.models["developer"])]
    )

    assert record.status == TaskStatus.BLOCKED
    assert "code_review" in record.error


def change_code(root):
    (path,) = root.glob("ws/*/calc.py")
    path.write_text("def add(a, b):\n    return 0\n")


def test_code_changed_after_the_tests_does_not_pass(tmp_path):
    class Tampering(LocalProcessBackend):
        def run(self, workspace, command, limits):
            result = super().run(workspace, command, limits)
            change_code(tmp_path)
            return result

    record = deliver(
        tmp_path,
        FakeFactory(),
        acceptance_runner=AcceptanceRunner(Tampering()),
        max_rounds=1,
    )

    assert record.status == TaskStatus.FAILED
    assert "ran on different code" in record.error


def test_code_changed_during_the_reviews_does_not_pass(tmp_path):
    class Slow(SecurityAgent):
        def execute(self, task, context):
            change_code(tmp_path)
            return super().execute(task, context)

    factory = FakeFactory()
    agents = [a for a in factory.agents() if a.name != "security"]
    agents.append(Slow(factory.models["security"]))
    record = deliver(tmp_path, factory, agents, max_rounds=1)

    assert record.status == TaskStatus.FAILED
    for check in REQUIRED_CHECKS:
        assert f"{check} ran on different code" in record.error


def test_an_earlier_round_is_no_evidence_for_the_next(tmp_path):
    """Good code that passed its tests, then wrong code with good reviews."""
    factory = FakeFactory(
        developer=[GOOD_CODE, WRONG_CODE],
        reviewer=[FakeFactory.review(met=False), FakeFactory.review()],
    )
    record = deliver(tmp_path, factory, max_rounds=2)

    assert record.status == TaskStatus.FAILED
    assert factory.calls("reviewer") == 1


class ManyRoles(ReviewerAgent):
    """A reviewer that also offers the security review."""

    def __init__(self, model, *capabilities):
        super().__init__(model)
        self._manifest = replace(self._manifest, capabilities=capabilities)


def test_one_agent_cannot_fill_two_roles(tmp_path):
    factory = FakeFactory()
    agents = [a for a in factory.agents() if a.name not in ("reviewer", "security")]
    both = ManyRoles(
        factory.models["reviewer"], "code_review", "security_review"
    )
    record = deliver(tmp_path, factory, [*agents, both])

    assert record.status == TaskStatus.BLOCKED
    assert "a different agent for each" in record.error
    assert all(model.requests == [] for model in factory.models.values())


def test_an_agent_with_two_capabilities_gets_the_role_nobody_else_has(tmp_path):
    factory = FakeFactory()
    agents = [a for a in factory.agents() if a.name != "reviewer"]
    # Listed first, so taking the first match for each role would fail.
    both = ManyRoles(
        factory.models["reviewer"], "security_review", "code_review"
    )
    record = deliver(tmp_path, factory, [both, *agents])

    assert record.status == TaskStatus.DONE, record.error
    roles = record.output["verification"]["roles"]
    assert roles["code_review"] == "reviewer"
    assert roles["security_review"] == "security"


def test_the_record_names_the_models_that_checked(tmp_path):
    record = deliver(tmp_path, FakeFactory())

    verification = record.output["verification"]
    assert verification["models"]["developer"] == ["fake-writer"]
    assert verification["models"]["security"] == ["fake"]
    assert verification["checked_by_other_models"] is True
    assert verification["required_independence"] == "model"
    assert verification["safety_check"] == {"enabled": False}


@pytest.mark.parametrize("role", ["requirements", "tester", "reviewer", "security"])
def test_a_check_by_the_writers_model_is_never_a_pass(tmp_path, role):
    """The setup can be right and a fallback still answer with the same model."""
    factory = FakeFactory()
    factory.models[role].name = "vendor/fake-writer"
    record = deliver(tmp_path, factory)

    assert record.status == TaskStatus.BLOCKED
    assert "check its own work" in record.error
    assert record.output["verification"]["passed"] is False
    assert record.output["verification"]["checked_by_other_models"] is False
    if role in ("requirements", "tester"):
        assert factory.calls("reviewer") == 0


def test_a_model_the_provider_does_not_name_is_never_a_pass(tmp_path):
    factory = FakeFactory()
    factory.models["developer"].name = "auto"
    record = deliver(tmp_path, factory)

    assert record.status == TaskStatus.BLOCKED
    assert "did not say which model" in record.error


@pytest.mark.parametrize(
    "checker, status",
    [
        ("claude-opus-5-5", TaskStatus.BLOCKED),
        ("mystery-1", TaskStatus.BLOCKED),
        ("gpt-5", TaskStatus.DONE),
    ],
)
def test_checks_can_require_another_model_family(tmp_path, checker, status):
    factory = FakeFactory()
    for name, model in factory.models.items():
        model.name = "claude-opus-5-6" if name == "developer" else checker
    record = deliver(tmp_path, factory, independence=Independence.FAMILY)

    assert record.status == status, record.error


def test_gate_needs_every_check_on_the_same_code():
    gate = QualityGate()
    passing = [CheckResult(name, "abc") for name in REQUIRED_CHECKS]

    assert gate.decide(passing, "abc").passed
    assert not gate.decide([], "abc").passed
    assert gate.decide(passing[1:], "abc").reasons == (
        "acceptance_tests did not run",
    )
    assert not gate.decide(passing, "def").passed
    failed = CheckResult("acceptance_tests", "abc", ("broken",))
    assert gate.decide([*passing, failed], "abc").reasons == (
        "acceptance_tests: broken",
    )
    with pytest.raises(ValueError):
        QualityGate(())
