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
    def acknowledge(self, task_id: str, attempt: int | None = None) -> None:
        """Complete an in-flight task.

        Pass the attempt number received from dequeue() to fail with
        TaskNotFoundError if the task has since been redelivered.
        """
        raise NotImplementedError

    @abstractmethod
    def extend_lease(self, task_id: str, attempt: int | None = None) -> None:
        """Restart the visibility timeout of an in-flight task.

        Raises TaskNotFoundError if the lease is no longer held.
        """
        raise NotImplementedError

    @abstractmethod
    def reject(self, task_id: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def size(self) -> int:
        raise NotImplementedError