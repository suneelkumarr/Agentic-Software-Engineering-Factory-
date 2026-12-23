from abc import ABC, abstractmethod
from app.agents.errors import AgentValidationError

from app.agents.errors import InvalidAgentResultError
from app.schemas.task import (
    AgentContext,
    AgentResult,
    TaskRequest,
)

class BaseAgent(ABC):

    def __init__(self, name: str, description: str):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Agent name cannot be empty")

        self.name = name.strip().lower()
        self.description = description

    def initialize(self, context: AgentContext) -> None:
        """Prepare resources before execution."""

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
        """Agent-specific execution logic."""

    def finalize(self, context: AgentContext) -> None:
        """Release resources after execution."""

    def run(
        self,
        task: TaskRequest,
        context: AgentContext,
    ) -> AgentResult:
        """
        Standard lifecycle:
        initialize -> validate -> execute -> finalize
        """

        initialized = False

        try:
            self.initialize(context)
            initialized = True

            self.validate(task, context)

            result = self.execute(task, context)

            if not isinstance(result, AgentResult):
                raise InvalidAgentResultError(
                    f"{self.name} returned an invalid result type"
                )

            return result

        finally:
            if initialized:
                self.finalize(context)