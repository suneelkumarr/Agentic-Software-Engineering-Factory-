from abc import ABC, abstractmethod

from app.schemas.task import ExecutionRecord

class ExecutionRepository(ABC):

    @abstractmethod
    def create(self, record: ExecutionRecord) -> None:
        """Persist a new execution record."""
        raise NotImplementedError

    @abstractmethod
    def update(self, record: ExecutionRecord) -> None:
        """Update an existing execution record."""
        raise NotImplementedError

    @abstractmethod
    def get(self, execution_id: str) -> ExecutionRecord | None:
        """Retrieve an execution by ID."""
        raise NotImplementedError

    @abstractmethod
    def list_all(self) -> list[ExecutionRecord]:
        """Return all execution records."""
        raise NotImplementedError