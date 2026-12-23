import pytest

from app.agents.developer import DeveloperAgent
from app.agents.registry import AgentRegistry
from app.schemas.task import TaskRequest, TaskStatus

def test_developer_agent_executes_task():

    agent = DeveloperAgent()

    task = TaskRequest(
        description="Create a REST API",
        agent_name="developer",
    )

    result = agent.execute(task)

    assert result.status == TaskStatus.DONE
    assert result.output["agent"] == "developer"

def test_registry_registers_and_finds_agent():

    registry = AgentRegistry()
    agent = DeveloperAgent()

    registry.register(agent)

    assert registry.get("developer") is agent

def test_registry_rejects_duplicate_agent():

    registry = AgentRegistry()

    registry.register(DeveloperAgent())

    with pytest.raises(ValueError):
        registry.register(DeveloperAgent())

def test_registry_rejects_unknown_agent():

    registry = AgentRegistry()

    with pytest.raises(KeyError):
        registry.get("unknown")