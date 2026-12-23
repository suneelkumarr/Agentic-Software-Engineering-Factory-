from dataclasses import dataclass
from datetime import datetime, timezone

from app.agents.base import BaseAgent
from app.agents.errors import (
    AgentNotFoundError,
    AgentUnavailableError,
)
from app.schemas.agent import AgentManifest

@dataclass(frozen=True)
class AgentRegistration:
    agent: BaseAgent
    manifest: AgentManifest
    registered_at: datetime

class AgentRegistry:

    def __init__(self):
        self._agents: dict[str, AgentRegistration] = {}

    def register(self, agent: BaseAgent) -> None:

        if not isinstance(agent, BaseAgent):
            raise TypeError(
                "Only BaseAgent instances can be registered"
            )

        manifest = agent.manifest
        name = manifest.name

        if name in self._agents:
            raise ValueError(
                f"Agent already registered: {name}"
            )

        self._agents[name] = AgentRegistration(
            agent=agent,
            manifest=manifest,
            registered_at=datetime.now(timezone.utc),
        )

    def get(self, name: str) -> BaseAgent:

        if not isinstance(name, str) or not name.strip():
            raise ValueError(
                "Agent name must be a non-empty string"
            )

        normalized_name = name.strip().lower()

        registration = self._agents.get(normalized_name)

        if registration is None:
            raise AgentNotFoundError(
                f"Agent not found: {normalized_name}"
            )

        if not registration.manifest.enabled:
            raise AgentUnavailableError(
                f"Agent is disabled: {normalized_name}"
            )

        return registration.agent

    def find_by_capabilities(
        self,
        required_capabilities: tuple[str, ...],
    ) -> list[BaseAgent]:

        if not isinstance(required_capabilities, (tuple, list)):
            raise TypeError(
                "required_capabilities must be a tuple or list"
            )

        required = set()

        for capability in required_capabilities:
            if not isinstance(capability, str) or not capability.strip():
                raise ValueError(
                    "Capabilities must be non-empty strings"
                )

            required.add(capability.strip().lower())

        matches = []

        for registration in self._agents.values():

            if not registration.manifest.enabled:
                continue

            available = set(
                registration.manifest.capabilities
            )

            if required.issubset(available):
                matches.append(registration.agent)

        return matches

    def list_agents(
        self,
        include_disabled: bool = False,
    ) -> list[dict]:

        agents = []

        for registration in self._agents.values():

            manifest = registration.manifest

            if not include_disabled and not manifest.enabled:
                continue

            agents.append({
                "name": manifest.name,
                "description": manifest.description,
                "version": manifest.version,
                "capabilities": list(manifest.capabilities),
                "tags": list(manifest.tags),
                "enabled": manifest.enabled,
                "registered_at": (
                    registration.registered_at.isoformat()
                ),
            })

        return agents

    def has_agent(self, name: str) -> bool:

        if not isinstance(name, str):
            return False

        return name.strip().lower() in self._agents