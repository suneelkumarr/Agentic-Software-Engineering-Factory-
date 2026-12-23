from app.agents.developer import DeveloperAgent
from app.agents.registry import AgentRegistry
from app.orchestrator.engine import Orchestrator
from app.schemas.task import TaskRequest, TaskStatus

def create_orchestrator():

    registry = AgentRegistry()
    registry.register(DeveloperAgent())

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