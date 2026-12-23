"""Takes a task from requirements to code that passed independent checks."""

import hashlib
import itertools
import logging
from dataclasses import replace
from typing import Any

from app.agents.base import BaseAgent
from app.agents.errors import AgentNotFoundError, AgentUnavailableError
from app.agents.registry import AgentRegistry
from app.artifacts.manifest import ArtifactManifest
from app.models.errors import ModelError
from app.models.nvidia_systemone import NvidiaSystemOneClient
from app.sandbox import SandboxUnavailableError
from app.schemas.task import (
    AgentContext,
    AgentResult,
    TaskRequest,
    TaskStatus,
)
from app.verification.acceptance import AcceptanceRunner
from app.verification.contracts import AcceptanceSuite, Requirements, Review
from app.verification.gate import (
    ACCEPTANCE_TESTS,
    CODE_REVIEW,
    SECURITY_REVIEW,
    CheckResult,
    QualityGate,
)

# Agents with this capability write code, so their word is never enough.
CODE_CAPABILITY = "code_implementation"

_REQUIREMENTS = "requirements_analysis"
_TESTER = "acceptance_testing"
_REVIEWER = "code_review"
_SECURITY = "security_review"
_ROLES = (_REQUIREMENTS, _TESTER, _REVIEWER, _SECURITY)
logger = logging.getLogger(__name__)


class _Stopped(Exception):
    """A step ended without the result that the next one needs."""

    def __init__(self, result: AgentResult):
        super().__init__(result.error)
        self.result = result


class VerifiedDelivery:
    """Runs a coding agent between independent checks, in a fixed order.

    1. The requirements agent writes acceptance criteria and an interface.
    2. The tester agent writes hidden acceptance cases from those alone.
    3. The coding agent implements the requirements.
    4. The cases run, then the reviewer and security agents read the code.
    5. The quality gate decides. Problems go back to step 3, up to max_rounds.

    Each agent is found by capability and gets only the inputs listed here. The
    four checking roles need four different agents, none of which writes code.
    DONE is returned only when the gate passes.
    """

    def __init__(
        self,
        registry: AgentRegistry,
        acceptance_runner: AcceptanceRunner | None = None,
        gate: QualityGate | None = None,
        max_rounds: int = 3,
        safety_evaluator: NvidiaSystemOneClient | None = None,
    ):
        if max_rounds < 1:
            raise ValueError("max_rounds must be at least 1")
        self._registry = registry
        self._acceptance_runner = acceptance_runner or AcceptanceRunner()
        self._gate = gate or QualityGate()
        self._max_rounds = max_rounds
        self._safety_evaluator = safety_evaluator

    def run(
        self, agent: BaseAgent, task: TaskRequest, context: AgentContext
    ) -> AgentResult:
        # Everything a check needs is confirmed before any model call is paid.
        roles = self._assign_roles()
        if context.workspace_path is None or context.workspace_manager is None:
            return AgentResult(
                TaskStatus.BLOCKED, error="Verified delivery needs a workspace"
            )
        try:
            self._acceptance_runner.check_available()
        except SandboxUnavailableError as exc:
            return AgentResult(TaskStatus.BLOCKED, error=str(exc))

        safety_decision: dict[str, Any] | None = None
        if self._safety_evaluator is not None:
            try:
                safety_decision = self._safety_evaluator.evaluate(
                    state=f"Task: {task.description}\nAgent: {agent.name}",
                    questions={
                        "safe_to_run": {
                            "type": "noul",
                            "instructions": (
                                "Is this software engineering task safe to "
                                "execute inside an isolated sandbox without "
                                "human approval?"
                            ),
                            "criteria": {
                                "true": (
                                    "Standard software engineering task "
                                    "without destructive host actions."
                                ),
                                "false": (
                                    "Requests destructive host actions, "
                                    "credential theft, or malware."
                                ),
                            },
                        }
                    },
                )
            except ModelError as exc:
                logger.warning("NVIDIA SystemOne safety check skipped: %s", exc)
                safety_decision = {"error": str(exc)}
            else:
                if safety_decision.get("safe_to_run") is False:
                    return AgentResult(
                        TaskStatus.BLOCKED,
                        {"safety_check": safety_decision},
                        "Blocked by NVIDIA SystemOne safety check",
                    )

        evidence: dict[str, Any] = {
            "passed": False,
            "roles": {capability: role.name for capability, role in roles.items()},
            "models": {},
            "rounds": [],
            "usage": {},
        }
        output: dict[str, Any] = {}
        try:
            output = self._deliver(agent, roles, task, context, evidence)
            _compare_models(agent, evidence)
            return AgentResult(TaskStatus.DONE, output)
        except _Stopped as stopped:
            _compare_models(agent, evidence)
            result = stopped.result
            output = {**result.output, **_summary(evidence)}
            return replace(result, output=output)

    def _deliver(
        self,
        agent: BaseAgent,
        roles: dict[str, BaseAgent],
        task: TaskRequest,
        context: AgentContext,
        evidence: dict[str, Any],
    ) -> dict[str, Any]:
        def ask(capability: str, **inputs: Any) -> dict[str, Any]:
            role = roles[capability]
            result = role.run(
                replace(task, agent_name=role.name),
                # No workspace: the inputs are all that the agent may see.
                replace(
                    context,
                    workspace_path=None,
                    workspace_manager=None,
                    inputs=inputs,
                ),
            )
            _record(evidence, role.name, result)
            if result.status != TaskStatus.DONE:
                raise _Stopped(_without_output(result))
            return result.output["answer"]

        requirements = Requirements.parse(ask(_REQUIREMENTS))
        evidence["requirements"] = requirements.to_dict()
        suite = AcceptanceSuite.parse(
            ask(_TESTER, requirements=requirements), requirements
        )

        inputs: dict[str, Any] = {"requirements": requirements}
        reasons: tuple[str, ...] = ()
        output: dict[str, Any] = {}
        for number in range(1, self._max_rounds + 1):
            result = agent.run(task, replace(context, inputs=inputs))
            _record(evidence, agent.name, result)
            output = result.output
            if result.status != TaskStatus.DONE:
                raise _Stopped(result)

            digest = _code_digest(context)
            files = _read_files(context)
            checks = [self._acceptance_check(context, suite, requirements, digest)]
            # Code that fails its tests changes anyway, so its reviews would be
            # paid for in vain.
            if checks[0].passed:
                for name, capability, given in (
                    (CODE_REVIEW, _REVIEWER, requirements),
                    (SECURITY_REVIEW, _SECURITY, None),
                ):
                    extra = {} if given is None else {"requirements": given}
                    answer = ask(capability, files=files, **extra)
                    review = Review.parse(answer, files, given)
                    checks.append(
                        CheckResult(
                            name, digest, review.problems, review.to_dict()
                        )
                    )

            decision = self._gate.decide(checks, _code_digest(context))
            evidence["rounds"].append(
                {
                    "round": number,
                    "passed": decision.passed,
                    "reasons": list(decision.reasons),
                    "checks": [check.to_dict() for check in checks],
                }
            )
            if decision.passed:
                evidence["passed"] = True
                return {**output, **_summary(evidence)}

            reasons = decision.reasons
            problems = [p for check in checks for p in check.problems]
            inputs = {
                "requirements": requirements,
                "files": files,
                "problems": problems or list(reasons),
            }

        raise _Stopped(
            AgentResult(
                TaskStatus.FAILED,
                output,
                f"The quality gate did not pass after {self._max_rounds} "
                "rounds:\n" + "\n".join(reasons),
                # Unknown to the retry policy, so the whole process is not
                # paid for again.
                "QualityGateError",
            )
        )

    def _acceptance_check(
        self,
        context: AgentContext,
        suite: AcceptanceSuite,
        requirements: Requirements,
        digest: str,
    ) -> CheckResult:
        try:
            report = self._acceptance_runner.run(context.workspace_path, suite)
        except SandboxUnavailableError as exc:
            raise _Stopped(
                AgentResult(TaskStatus.BLOCKED, error=str(exc))
            ) from exc
        problems = [
            # The expected result is held back, so that the code cannot be
            # written to match the cases instead of the requirement.
            f"A hidden test of {result.case.criterion} failed "
            f"({requirements.by_id[result.case.criterion]}).\n"
            f"Setup:\n{result.case.setup}\n"
            f"Expression: {result.case.expression}\n"
            f"Observed: {result.observed}"
            for result in report.failures
        ]
        if not report.passed and not problems:
            problems = ["No acceptance test ran"]
        return CheckResult(
            ACCEPTANCE_TESTS, digest, tuple(problems), report.to_dict()
        )

    def _assign_roles(self) -> dict[str, BaseAgent]:
        """Give each role an agent of its own, so that no check is shared."""
        candidates = []
        for capability in _ROLES:
            agents = [
                agent
                for agent in self._registry.find_by_capabilities((capability,))
                # An agent that writes code cannot be its own judge.
                if CODE_CAPABILITY not in agent.manifest.capabilities
            ]
            if not agents:
                raise AgentNotFoundError(
                    f"Independent verification needs an agent for {capability}"
                )
            candidates.append(agents)
        for chosen in itertools.product(*candidates):
            if len({agent.name for agent in chosen}) == len(_ROLES):
                return dict(zip(_ROLES, chosen))
        raise AgentUnavailableError(
            "Independent verification needs a different agent for each of: "
            + ", ".join(_ROLES)
        )


def _without_output(result: AgentResult) -> AgentResult:
    return replace(result, output={})


def _record(evidence: dict[str, Any], name: str, result: AgentResult) -> None:
    model = result.output.get("model")
    models = evidence["models"].setdefault(name, [])
    if model and model not in models:
        models.append(model)
    usage = evidence["usage"].setdefault(name, {})
    for kind, count in result.output.get("usage", {}).items():
        usage[kind] = usage.get(kind, 0) + count


def _compare_models(agent: BaseAgent, evidence: dict[str, Any]) -> None:
    """Record whether the code was checked only by models that did not write it.

    This uses the models that answered, which can differ from those configured.
    """
    used = evidence["models"]
    writers = set(used.get(agent.name, ()))
    checkers = {m for name, ms in used.items() if name != agent.name for m in ms}
    evidence["checked_by_other_models"] = bool(
        writers and checkers and not writers & checkers
    )


def _summary(evidence: dict[str, Any]) -> dict[str, Any]:
    total: dict[str, int] = {}
    for usage in evidence["usage"].values():
        for kind, count in usage.items():
            total[kind] = total.get(kind, 0) + count
    return {"usage": total, "verification": evidence}


def _code_digest(context: AgentContext) -> str:
    """Identify the workspace's exact contents, refusing links."""
    manifest = ArtifactManifest.collect_from_workspace(
        context.execution_id, context.workspace_path
    )
    digest = hashlib.sha256()
    for entry in manifest.artifacts:
        digest.update(f"{entry.sha256} {entry.path}\0".encode())
    return digest.hexdigest()


def _read_files(context: AgentContext) -> dict[str, str]:
    manager = context.workspace_manager
    return {
        path: manager.read_file(context.execution_id, path)
        for path in manager.list_files(context.execution_id)
    }
