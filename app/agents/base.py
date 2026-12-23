from abc import ABC, abstractmethod

from app.agents.errors import (
    AgentValidationError,
    InvalidAgentResultError,
)
from app.schemas.agent import AgentManifest
from app.schemas.task import (
    AgentContext,
    AgentResult,
    TaskRequest,
)

class BaseAgent(ABC):

    def __init__(
        self,
        name: str,
        description: str,
        version: str = "1.0.0",
        capabilities: tuple[str, ...] = (),
        tags: tuple[str, ...] = (),
        enabled: bool = True,
    ):

        self._manifest = AgentManifest(
            name=name,
            description=description,
            version=version,
            capabilities=capabilities,
            tags=tags,
            enabled=enabled,
        )

    @property
    def name(self) -> str:
        return self._manifest.name

    @property
    def description(self) -> str:
        return self._manifest.description

    @property
    def manifest(self) -> AgentManifest:
        return self._manifest

    def initialize(self, context: AgentContext) -> None:
        pass

    def validate(
        self,
        task: TaskRequest,
        context: AgentContext,
    ) -> None:

        if task.agent_name != self.name:
            raise AgentValidationError(
                "Task assigned to incorrect agent"
            )

    @abstractmethod
    def execute(
        self,
        task: TaskRequest,
        context: AgentContext,
    ) -> AgentResult:
        raise NotImplementedError

    def finalize(self, context: AgentContext) -> None:
        pass

    def run(
        self,
        task: TaskRequest,
        context: AgentContext,
    ) -> AgentResult:

        initialized = False

        try:
            self.initialize(context)
            initialized = True

            self.validate(task, context)

            result = self.execute(task, context)

            if not isinstance(result, AgentResult):
                raise InvalidAgentResultError(
                    f"{self.name} returned invalid result"
                )

            return result

        finally:
            if initialized:
                self.finalize(context)