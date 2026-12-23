import pytest

from app.agents.developer import DeveloperAgent
from app.agents.registry import AgentRegistry
from app.agents.base import BaseAgent
from app.schemas.agent import AgentManifest

def test_agent_manifest_normalizes_metadata():

    manifest = AgentManifest(
        name=" Developer ",
        description=" Software Development ",
        version="1.0.0",
        capabilities=("Python_Development", "API_Development"),
        tags=("Backend",),
    )

    assert manifest.name == "developer"
    assert manifest.description == "Software Development"
    assert manifest.capabilities == (
        "python_development",
        "api_development",
    )
    assert manifest.tags == ("backend",)

def test_manifest_rejects_duplicate_capabilities():

    with pytest.raises(ValueError):
        AgentManifest(
            name="developer",
            description="Developer agent",
            version="1.0.0",
            capabilities=("python", "python"),
        )

def test_registry_registers_agent():

    registry = AgentRegistry()
    agent = DeveloperAgent()

    registry.register(agent)

    assert registry.get("developer") is agent

def test_registry_rejects_duplicate_agent():

    registry = AgentRegistry()
    registry.register(DeveloperAgent())

    with pytest.raises(ValueError):
        registry.register(DeveloperAgent())

def test_registry_finds_agent_by_capability():

    registry = AgentRegistry()
    agent = DeveloperAgent()

    registry.register(agent)

    matches = registry.find_by_capabilities(
        ("python_development",)
    )

    assert matches == [agent]

def test_registry_requires_all_capabilities():

    registry = AgentRegistry()
    agent = DeveloperAgent()

    registry.register(agent)

    matches = registry.find_by_capabilities(
        (
            "python_development",
            "api_development",
        )
    )

    assert matches == [agent]

def test_registry_returns_empty_when_capability_missing():

    registry = AgentRegistry()
    registry.register(DeveloperAgent())

    matches = registry.find_by_capabilities(
        ("mobile_development",)
    )

    assert matches == []

def test_registry_lists_agent_metadata():

    registry = AgentRegistry()
    registry.register(DeveloperAgent())

    agents = registry.list_agents()

    assert len(agents) == 1
    assert agents[0]["name"] == "developer"
    assert agents[0]["version"] == "2.0.0"
    assert "python_development" in agents[0]["capabilities"]

def test_registry_rejects_invalid_agent():

    registry = AgentRegistry()

    with pytest.raises(TypeError):
        registry.register(object())

def test_registry_detects_registered_agent():

    registry = AgentRegistry()
    registry.register(DeveloperAgent())

    assert registry.has_agent("DEVELOPER") is True
    assert registry.has_agent("security") is False

def test_disabled_agent_is_not_discoverable():

    class DisabledAgent(BaseAgent):

        def __init__(self):
            super().__init__(
                name="disabled_agent",
                description="Disabled test agent",
                enabled=False,
            )

        def execute(self, task, context):
            raise NotImplementedError

    registry = AgentRegistry()
    registry.register(DisabledAgent())

    assert registry.find_by_capabilities(()) == []
    assert registry.list_agents() == []
    assert registry.list_agents(include_disabled=True)[0]["enabled"] is False