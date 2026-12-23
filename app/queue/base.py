from abc import ABC, abstractmethod

from app.schemas.task import TaskRequest

class TaskQueue(ABC):

    @abstractmethod
    def enqueue(self, task: TaskRequest) -> None:
        raise NotImplementedError

    @abstractmethod
    def dequeue(self) -> TaskRequest:
        raise NotImplementedError

    @abstractmethod
    def acknowledge(self, task_id: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def reject(self, task_id: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def size(self) -> int:
        raise NotImplementedError