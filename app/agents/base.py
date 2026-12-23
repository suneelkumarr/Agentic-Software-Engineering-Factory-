from abc import ABC, abstractmethod

from app.schemas.task import AgentResult, TaskRequest

class BaseAgent(ABC):

    def __init__(self, name: str, description: str):
        self.name = name
        self.description = description

    @abstractmethod
    def execute(self, task: TaskRequest) -> AgentResult:
        """
        Execute a task and return a structured result.
        """
        raise NotImplementedError