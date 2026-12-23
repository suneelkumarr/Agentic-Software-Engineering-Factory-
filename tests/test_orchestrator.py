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

    task = TaskRequest(
        description="Build a refund API",
        agent_name="developer",
    )

    result = orchestrator.execute(task)

    assert result.status == TaskStatus.DONE
    assert result.started_at is not None
    assert result.completed_at is not None
    assert result.error is None

def test_orchestrator_blocks_unknown_agent():

    orchestrator = create_orchestrator()

    task = TaskRequest(
        description="Build a security scanner",
        agent_name="security",
    )

    result = orchestrator.execute(task)

    assert result.status == TaskStatus.BLOCKED
    assert result.error is not None

def test_orchestrator_marks_agent_exception_as_failed():

    class BrokenAgent(DeveloperAgent):

        def execute(self, task):
            raise RuntimeError("Simulated agent failure")

    registry = AgentRegistry()
    registry.register(BrokenAgent())

    orchestrator = Orchestrator(registry)

    task = TaskRequest(
        description="Test failure handling",
        agent_name="developer",
    )

    result = orchestrator.execute(task)

    assert result.status == TaskStatus.FAILED
    assert "Simulated agent failure" in result.error