import pytest

from app.agents.developer import DeveloperAgent
from app.agents.errors import AgentValidationError
from app.agents.registry import AgentRegistry
from app.orchestrator.engine import Orchestrator
from app.repositories import (
    InMemoryExecutionRepository,
    SQLiteExecutionRepository,
)
from app.schemas.task import AgentResult, TaskRequest, TaskStatus
from tests.support import CompletingAgent

def create_orchestrator():

    registry = AgentRegistry()
    registry.register(CompletingAgent())

    return Orchestrator(registry)

def test_orchestrator_executes_task():

    orchestrator = create_orchestrator()

    task = TaskRequest("Build refund API", "developer")
    result = orchestrator.execute(task)

    assert result.status == TaskStatus.DONE
    assert result.started_at is not None
    assert result.completed_at is not None
    assert result.execution_id is not None
    assert result.correlation_id is not None
    assert result.error is None

def test_orchestrator_blocks_unknown_agent():

    orchestrator = create_orchestrator()

    task = TaskRequest("Build scanner", "security")
    result = orchestrator.execute(task)

    assert result.status == TaskStatus.BLOCKED
    assert result.error_type == "AgentNotFoundError"

def test_internal_key_error_is_not_blocked():

    class BrokenAgent(DeveloperAgent):

        def execute(self, task, context):
            raise KeyError("Internal agent bug")

    registry = AgentRegistry()
    registry.register(BrokenAgent())

    orchestrator = Orchestrator(registry)

    task = TaskRequest("Test internal error", "developer")
    result = orchestrator.execute(task)

    assert result.status == TaskStatus.FAILED
    assert result.error_type == "KeyError"

def test_orchestrator_records_agent_failure():

    class BrokenAgent(DeveloperAgent):

        def execute(self, task, context):
            raise RuntimeError("Agent execution failed")

    registry = AgentRegistry()
    registry.register(BrokenAgent())

    orchestrator = Orchestrator(registry)

    task = TaskRequest("Test failure", "developer")
    result = orchestrator.execute(task)

    assert result.status == TaskStatus.FAILED
    assert "Agent execution failed" in result.error 

def test_orchestrator_records_state_history():

    orchestrator = create_orchestrator()

    task = TaskRequest("Build refund API", "developer")
    result = orchestrator.execute(task)

    assert result.status == TaskStatus.DONE
    assert len(result.state_history) == 2

    assert result.state_history[0]["from_status"] == "PENDING"
    assert result.state_history[0]["to_status"] == "RUNNING"

    assert result.state_history[1]["from_status"] == "RUNNING"
    assert result.state_history[1]["to_status"] == "DONE"

def test_unknown_agent_is_blocked_without_running():

    orchestrator = create_orchestrator()

    task = TaskRequest("Build scanner", "security")
    result = orchestrator.execute(task)

    assert result.status == TaskStatus.BLOCKED
    assert result.started_at is None
    assert len(result.state_history) == 1

    assert result.state_history[0]["from_status"] == "PENDING"
    assert result.state_history[0]["to_status"] == "BLOCKED"

def test_failed_agent_has_running_to_failed_history():

    class BrokenAgent(DeveloperAgent):

        def execute(self, task, context):
            raise RuntimeError("Execution failure")

    registry = AgentRegistry()
    registry.register(BrokenAgent())

    orchestrator = Orchestrator(registry)

    task = TaskRequest("Test failure", "developer")
    result = orchestrator.execute(task)

    assert result.status == TaskStatus.FAILED
    assert len(result.state_history) == 2

    assert result.state_history[1]["from_status"] == "RUNNING"
    assert result.state_history[1]["to_status"] == "FAILED"


def test_orchestrator_persists_execution_in_memory():

    registry = AgentRegistry()
    registry.register(CompletingAgent())
    repository = InMemoryExecutionRepository()

    orchestrator = Orchestrator(registry, repository=repository)

    task = TaskRequest("Persist task", "developer")
    result = orchestrator.execute(task)

    stored = repository.get(result.execution_id)
    assert stored is not None
    assert stored.status == TaskStatus.DONE
    assert stored.completed_at is not None
    assert stored.execution_id == result.execution_id
    assert len(stored.state_history) == 2


def test_orchestrator_persists_blocked_and_failed_in_sqlite(tmp_path):

    class BrokenAgent(DeveloperAgent):

        def execute(self, task, context):
            raise RuntimeError("DB failure test")

    registry = AgentRegistry()
    registry.register(BrokenAgent())
    repository = SQLiteExecutionRepository(tmp_path / "orchestrator.db")

    orchestrator = Orchestrator(registry, repository=repository)

    blocked_task = TaskRequest("Missing agent", "security")
    blocked_result = orchestrator.execute(blocked_task)

    failed_task = TaskRequest("Broken agent", "developer")
    failed_result = orchestrator.execute(failed_task)

    blocked_record = repository.get(blocked_result.execution_id)
    assert blocked_record is not None
    assert blocked_record.status == TaskStatus.BLOCKED
    assert blocked_record.error_type == "AgentNotFoundError"
    assert blocked_record.completed_at is not None

    failed_record = repository.get(failed_result.execution_id)
    assert failed_record is not None
    assert failed_record.status == TaskStatus.FAILED
    assert failed_record.error_type == "RuntimeError"
    assert failed_record.completed_at is not None


@pytest.mark.parametrize(
    ("original", "expected_status"),
    [
        (TimeoutError("Agent timed out"), TaskStatus.FAILED),
        (AgentValidationError("Agent rejected task"), TaskStatus.BLOCKED),
    ],
)
def test_cleanup_failure_keeps_original_exception(
    tmp_path, original, expected_status
):

    class BrokenAgent(DeveloperAgent):

        def execute(self, task, context):
            raise original

        def finalize(self, context):
            raise RuntimeError("Cleanup broke")

    registry = AgentRegistry()
    registry.register(BrokenAgent())
    repository = SQLiteExecutionRepository(tmp_path / "orchestrator.db")

    result = Orchestrator(registry, repository=repository).execute(
        TaskRequest("Test cleanup failure", "developer")
    )

    stored = repository.get(result.execution_id)
    assert stored.status == expected_status
    assert stored.error_type == type(original).__name__
    assert stored.error == (
        f"{original}\nCleanup also failed: RuntimeError: Cleanup broke"
    )
    assert stored.state_history[-1]["reason"] == stored.error


@pytest.mark.parametrize("status", [TaskStatus.FAILED, TaskStatus.BLOCKED])
def test_cleanup_failure_keeps_returned_failure(status):

    class FailingAgent(DeveloperAgent):

        def execute(self, task, context):
            return AgentResult(
                status=status,
                output={"step": "build"},
                error="Build failed",
            )

        def finalize(self, context):
            raise RuntimeError("Cleanup broke")

    registry = AgentRegistry()
    registry.register(FailingAgent())

    result = Orchestrator(registry).execute(
        TaskRequest("Test cleanup failure", "developer")
    )

    assert result.status == status
    assert result.output == {"step": "build"}
    assert result.error == (
        "Build failed\nCleanup also failed: RuntimeError: Cleanup broke"
    )


def test_cleanup_failure_after_success_is_recorded():

    class BrokenCleanupAgent(CompletingAgent):

        def finalize(self, context):
            raise RuntimeError("Cleanup broke")

    registry = AgentRegistry()
    registry.register(BrokenCleanupAgent())

    result = Orchestrator(registry).execute(
        TaskRequest("Test cleanup failure", "developer")
    )

    assert result.status == TaskStatus.FAILED
    assert result.error_type == "RuntimeError"
    assert result.error == "Cleanup broke"
