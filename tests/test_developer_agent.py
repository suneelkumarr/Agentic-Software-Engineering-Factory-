import json

import pytest

from app.agents.developer import DeveloperAgent
from app.agents.registry import AgentRegistry
from app.models import (
    FakeModel,
    ModelConfigurationError,
    ModelOutputError,
    ModelOutputTruncatedError,
    ModelRefusedError,
    ModelUnavailableError,
)
from app.orchestrator.engine import Orchestrator
from app.queue.in_memory import InMemoryTaskQueue
from app.sandbox import SandboxLimits, SandboxUnavailableError
from app.schemas.task import AgentContext, TaskRequest, TaskStatus
from app.verification import PytestRunner
from app.workers.worker import Worker
from app.workspaces import LocalWorkspaceManager
from tests.support import UncheckedDelivery

TESTS = (
    "from calc import add\n\n"
    "def test_add():\n    assert add(2, 3) == 5\n"
)
GOOD = {"calc.py": "def add(a, b):\n    return a + b\n", "test_calc.py": TESTS}
BROKEN = {"calc.py": "def add(a, b):\n    return a - b\n", "test_calc.py": TESTS}


def reply(files, summary="Adds numbers"):
    return json.dumps(
        {
            "summary": summary,
            "files": [
                {"path": path, "content": content}
                for path, content in files.items()
            ],
        }
    )


def run(tmp_path, replies, **kwargs):
    model = FakeModel(replies)
    registry = AgentRegistry()
    registry.register(DeveloperAgent(model=model, **kwargs))
    manager = LocalWorkspaceManager(tmp_path / "workspaces")
    record = Orchestrator(
        registry, workspace_manager=manager, delivery=UncheckedDelivery()
    ).execute(
        TaskRequest("Write an add function", "developer")
    )
    return record, model, manager


def test_done_when_generated_tests_pass(tmp_path):
    record, model, manager = run(tmp_path, [reply(GOOD)])

    assert record.status == TaskStatus.DONE
    assert record.output["tests"]["success"] is True
    assert record.output["tests"]["passed"] == 1
    assert record.output["attempts"] == 1
    assert record.output["files"] == ["calc.py", "test_calc.py"]
    assert manager.read_file(record.execution_id, "calc.py") == GOOD["calc.py"]
    assert {"calc.py", "test_calc.py"} <= {a["path"] for a in record.artifacts}
    assert model.requests[0].messages[0].content == "Write an add function"


def test_failing_tests_are_sent_back_and_fixed(tmp_path):
    record, model, _ = run(tmp_path, [reply(BROKEN), reply(GOOD)])

    assert record.status == TaskStatus.DONE
    assert record.output["attempts"] == 2
    assert record.output["usage"] == {"input_tokens": 2, "output_tokens": 2}
    first, second = model.requests
    # The history only grows, so providers can cache it.
    assert second.messages[: len(first.messages)] == first.messages
    assert "assert -1 == 5" in second.messages[-1].content


def test_failed_when_tests_never_pass(tmp_path):
    record, model, _ = run(tmp_path, lambda request: reply(BROKEN))

    assert record.status == TaskStatus.FAILED
    assert len(model.requests) == 3
    assert record.output["tests"]["failed"] == 1
    assert "No verified code after 3 attempts" in record.error


@pytest.mark.parametrize(
    "test_file",
    [
        "import pytest\n\n@pytest.mark.skip\ndef test_add():\n    pass\n",
        "import os\n\ndef test_add():\n    os._exit(0)\n",
        "x = 1\n",
        "import missing_module\n\ndef test_add():\n    pass\n",
    ],
    ids=["all skipped", "exits with 0", "no tests", "import error"],
)
def test_not_done_without_a_passing_test(tmp_path, test_file):
    files = {**GOOD, "test_calc.py": test_file}
    record, _, _ = run(tmp_path, [reply(files)], max_attempts=1)

    assert record.status == TaskStatus.FAILED
    assert record.output["tests"]["success"] is False


def test_failed_when_tests_hang(tmp_path):
    files = {
        **GOOD,
        "test_calc.py": "import time\n\ndef test_add():\n    time.sleep(60)\n",
    }
    record, _, _ = run(
        tmp_path,
        [reply(files)],
        max_attempts=1,
        test_runner=PytestRunner(limits=SandboxLimits(timeout_seconds=2)),
    )

    assert record.status == TaskStatus.FAILED
    assert record.output["tests"]["timed_out"] is True


def test_generated_code_cannot_see_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    files = {
        **GOOD,
        "test_calc.py": (
            "import os\n\ndef test_env():\n"
            "    assert 'ANTHROPIC_API_KEY' not in os.environ\n"
        ),
    }
    record, _, _ = run(tmp_path, [reply(files)], max_attempts=1)

    assert record.status == TaskStatus.DONE, record.error


def test_files_dropped_from_a_fix_are_removed(tmp_path):
    first = {**BROKEN, "pkg/old.py": "x = 1\n"}
    record, _, manager = run(tmp_path, [reply(first), reply(GOOD)])

    assert record.status == TaskStatus.DONE
    assert "pkg/old.py" not in manager.list_files(record.execution_id)


@pytest.mark.parametrize(
    "files",
    [
        {**GOOD, "../escape.py": "x = 1"},
        {**GOOD, "/tmp/escape.py": "x = 1"},
        {**GOOD, "..\\escape.py": "x = 1"},
        {**GOOD, "C:/escape.py": "x = 1"},
        {**GOOD, "a\0b.py": "x = 1"},
        {**GOOD, ".": "x = 1"},
        {**GOOD, "calc.py/inner.py": "x = 1"},
        {**GOOD, "conftest.py": "x = 1"},
        {**GOOD, "big.txt": "x" * 1_000_001},
        {**GOOD, "bad.txt": "\ud800"},
        {"calc.py": GOOD["calc.py"]},
        {"test_calc.py": TESTS},
        {},
    ],
)
def test_unsafe_or_incomplete_proposals_write_nothing(tmp_path, files):
    record, _, manager = run(tmp_path, [reply(files)], max_attempts=1)

    assert record.status == TaskStatus.FAILED
    assert "rejected" in record.error
    assert not [
        name
        for name in manager.list_files(record.execution_id)
        if name != "artifact_manifest.json"
    ]
    assert not (manager.root_dir / "escape.py").exists()


@pytest.mark.parametrize("text", ["not json", "[]", "{}", '{"summary": 1}', ""])
def test_malformed_response_is_sent_back(tmp_path, text):
    record, model, _ = run(tmp_path, [text, reply(GOOD)])

    assert record.status == TaskStatus.DONE
    assert "rejected" in model.requests[1].messages[-1].content


@pytest.mark.parametrize(
    "error, asks_for_less",
    [
        (ModelOutputError("no text"), False),
        (ModelOutputTruncatedError("cut off"), True),
    ],
)
def test_unusable_answer_is_sent_back_with_the_reason(
    tmp_path, error, asks_for_less
):
    record, model, _ = run(tmp_path, [error, reply(GOOD)])

    assert record.status == TaskStatus.DONE
    first, second = model.requests
    assert second.messages[: len(first.messages)] == first.messages
    assert [m.role for m in second.messages] == ["user", "assistant", "user"]
    feedback = second.messages[-1].content
    assert str(error) in feedback
    assert ("shorter" in feedback) is asks_for_less


def test_no_request_is_repeated_when_answers_stay_unusable(tmp_path):
    record, model, _ = run(
        tmp_path, lambda request: ModelOutputTruncatedError("cut off")
    )

    assert record.status == TaskStatus.FAILED
    assert "cut off" in record.error
    assert len(model.requests) == 3
    assert len({request.messages for request in model.requests}) == 3


def test_files_go_through_the_orchestrators_workspace_manager(tmp_path):
    calls = []

    class RecordingManager(LocalWorkspaceManager):
        def write_file(self, execution_id, relative_path, content):
            calls.append(("write", execution_id, relative_path))
            return super().write_file(execution_id, relative_path, content)

        def delete_file(self, execution_id, relative_path):
            calls.append(("delete", execution_id, relative_path))
            super().delete_file(execution_id, relative_path)

    registry = AgentRegistry()
    first = {**BROKEN, "old.py": "x = 1\n"}
    registry.register(DeveloperAgent(FakeModel([reply(first), reply(GOOD)])))
    record = Orchestrator(
        registry,
        workspace_manager=RecordingManager(tmp_path / "ws"),
        delivery=UncheckedDelivery(),
    ).execute(TaskRequest("Write an add function", "developer"))

    assert record.status == TaskStatus.DONE
    assert {execution_id for _, execution_id, _ in calls} == {record.execution_id}
    assert [(kind, path) for kind, _, path in calls] == [
        ("write", "calc.py"),
        ("write", "test_calc.py"),
        ("write", "old.py"),
        ("delete", "old.py"),
        ("write", "calc.py"),
        ("write", "test_calc.py"),
    ]


@pytest.mark.parametrize(
    "error, status, error_type",
    [
        (ModelConfigurationError("bad key"), TaskStatus.BLOCKED, None),
        (
            ModelRefusedError("declined"),
            TaskStatus.FAILED,
            "ModelRefusedError",
        ),
        (
            ModelUnavailableError("overloaded"),
            TaskStatus.FAILED,
            "AgentExecutionError",
        ),
    ],
)
def test_model_errors_map_to_statuses(tmp_path, error, status, error_type):
    record, model, _ = run(tmp_path, [error])

    assert record.status == status
    assert record.error_type == error_type
    assert record.error == str(error)
    assert len(model.requests) == 1


@pytest.mark.parametrize(
    "replies, retries",
    [
        ([ModelUnavailableError("busy")], 1),
        ([ModelRefusedError("declined")], 0),
        (["not json"] * 3, 0),
    ],
    ids=["unavailable", "refused", "attempts exhausted"],
)
def test_worker_retries_only_temporary_failures(tmp_path, replies, retries):
    registry = AgentRegistry()
    registry.register(DeveloperAgent(FakeModel(replies)))
    queue = InMemoryTaskQueue()
    worker = Worker(
        "worker-001",
        queue=queue,
        orchestrator=Orchestrator(
            registry,
            workspace_manager=LocalWorkspaceManager(tmp_path / "ws"),
            delivery=UncheckedDelivery(),
        ),
    )
    queue.enqueue(TaskRequest("Write an add function", "developer"))

    assert worker.process_one().status == TaskStatus.FAILED
    assert worker.retry_scheduler.pending_count() == retries
    assert worker.dead_letter_queue.size() == 1 - retries


def test_blocked_without_a_model(tmp_path):
    task = TaskRequest("Create API", "developer")
    context = AgentContext(task_id=task.task_id, workspace_path=tmp_path)
    result = DeveloperAgent().run(task, context)

    assert result.status == TaskStatus.BLOCKED
    assert "MODEL_PROVIDER" in result.error


def test_blocked_without_a_workspace():
    task = TaskRequest("Create API", "developer")
    model = FakeModel([reply(GOOD)])
    result = DeveloperAgent(model).run(task, AgentContext(task_id=task.task_id))

    assert result.status == TaskStatus.BLOCKED
    assert model.requests == []


@pytest.mark.parametrize("fails_on", ["check_available", "run"])
def test_blocked_without_a_working_sandbox(tmp_path, monkeypatch, fails_on):
    def unavailable(*args):
        raise SandboxUnavailableError("Docker is not available.")

    monkeypatch.setattr(PytestRunner, fails_on, unavailable)
    record, model, _ = run(tmp_path, [reply(GOOD)])

    assert record.status == TaskStatus.BLOCKED
    assert record.error == "Docker is not available."
    # No model call is paid for when the problem is known up front.
    assert len(model.requests) == (0 if fails_on == "check_available" else 1)
