import pytest
from app.agents.errors import AgentNotFoundError
from app.agents.developer import DeveloperAgent
from app.agents.errors import InvalidAgentResultError
from app.agents.registry import AgentRegistry
from app.schemas.task import (
    AgentContext,
    AgentResult,
    TaskRequest,
    TaskStatus,
)

def test_developer_agent_executes_task():

    agent = DeveloperAgent()
    task = TaskRequest("Create API", "developer")
    context = AgentContext(task_id=task.task_id)

    result = agent.run(task, context)

    assert result.status == TaskStatus.DONE
    assert result.output["agent"] == "developer"

def test_registry_registers_and_finds_agent():

    registry = AgentRegistry()
    agent = DeveloperAgent()

    registry.register(agent)

    assert registry.get("DEVELOPER") is agent

def test_registry_rejects_duplicate_agent():

    registry = AgentRegistry()
    registry.register(DeveloperAgent())

    with pytest.raises(ValueError):
        registry.register(DeveloperAgent())

def test_registry_rejects_unknown_agent():

    registry = AgentRegistry()

    with pytest.raises(AgentNotFoundError):
        registry.get("unknown")

def test_task_rejects_empty_description():

    with pytest.raises(ValueError):
        TaskRequest("   ", "developer")

def test_task_rejects_invalid_metadata():

    with pytest.raises(TypeError):
        TaskRequest("Create API", "developer", metadata=[])

def test_agent_result_rejects_non_terminal_status():

    with pytest.raises(ValueError):
        AgentResult(status=TaskStatus.RUNNING)

def test_agent_result_requires_error_for_failure():

    with pytest.raises(ValueError):
        AgentResult(status=TaskStatus.FAILED)

def test_agent_result_rejects_invalid_output():

    with pytest.raises(TypeError):
        AgentResult(
            status=TaskStatus.DONE,
            output="not a dictionary",
        )

def test_agent_lifecycle_order():

    events = []

    class LifecycleAgent(DeveloperAgent):

        def initialize(self, context):
            events.append("initialize")

        def validate(self, task, context):
            events.append("validate")

        def execute(self, task, context):
            events.append("execute")
            return AgentResult(status=TaskStatus.DONE)

        def finalize(self, context):
            events.append("finalize")

    agent = LifecycleAgent()
    task = TaskRequest("Test lifecycle", "developer")
    context = AgentContext(task_id=task.task_id)

    agent.run(task, context)

    assert events == [
        "initialize",
        "validate",
        "execute",
        "finalize",
    ]

def test_finalize_runs_when_execution_fails():

    events = []

    class BrokenAgent(DeveloperAgent):

        def execute(self, task, context):
            raise RuntimeError("Execution failed")

        def finalize(self, context):
            events.append("finalize")

    agent = BrokenAgent()
    task = TaskRequest("Test failure", "developer")
    context = AgentContext(task_id=task.task_id)

    with pytest.raises(RuntimeError):
        agent.run(task, context)

    assert events == ["finalize"]

def test_invalid_agent_result_is_rejected():

    class InvalidAgent(DeveloperAgent):

        def execute(self, task, context):
            return {"status": "DONE"}

    agent = InvalidAgent()
    task = TaskRequest("Test invalid result", "developer")
    context = AgentContext(task_id=task.task_id)

    with pytest.raises(InvalidAgentResultError):
        agent.run(task, context)