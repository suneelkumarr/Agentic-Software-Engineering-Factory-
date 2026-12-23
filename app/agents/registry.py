from app.agents.base import BaseAgent

class AgentRegistry:

    def __init__(self):
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        name = agent.name.lower()

        if name in self._agents:
            raise ValueError(f"Agent already registered: {name}")

        self._agents[name] = agent

    def get(self, name: str) -> BaseAgent:
        agent = self._agents.get(name.lower())

        if agent is None:
            raise KeyError(f"Agent not found: {name}")

        return agent

    def list_agents(self) -> list[dict[str, str]]:
        return [
            {
                "name": agent.name,
                "description": agent.description,
            }
            for agent in self._agents.values()
        ]