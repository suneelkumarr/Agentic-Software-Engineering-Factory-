from app.agents.base import BaseAgent
from app.agents.errors import AgentNotFoundError

class AgentRegistry:

    def __init__(self):
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:

        if not isinstance(agent, BaseAgent):
            raise TypeError("Only BaseAgent instances can be registered")

        name = agent.name.strip().lower()

        if name in self._agents:
            raise ValueError(f"Agent already registered: {name}")

        self._agents[name] = agent

    def get(self, name: str) -> BaseAgent:

        if not isinstance(name, str) or not name.strip():
            raise ValueError("Agent name must be a non-empty string")

        normalized_name = name.strip().lower()

        agent = self._agents.get(normalized_name)

        if agent is None:
            raise AgentNotFoundError(
                f"Agent not found: {normalized_name}"
            )

        return agent

    def list_agents(self) -> list[dict[str, str]]:

        return [
            {
                "name": agent.name,
                "description": agent.description,
            }
            for agent in self._agents.values()
        ]