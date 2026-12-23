from copy import deepcopy

from app.repositories.base import ExecutionRepository
from app.repositories.errors import (
    DuplicateExecutionError,
    ExecutionNotFoundError,
)
from app.schemas.task import ExecutionRecord

class InMemoryExecutionRepository(ExecutionRepository):

    def __init__(self):
        self._records: dict[str, ExecutionRecord] = {}

    def create(self, record: ExecutionRecord) -> None:

        execution_id = record.execution_id

        if not execution_id:
            raise ValueError("execution_id is required")

        if execution_id in self._records:
            raise DuplicateExecutionError(
                f"Execution already exists: {execution_id}"
            )

        self._records[execution_id] = deepcopy(record)

    def update(self, record: ExecutionRecord) -> None:

        execution_id = record.execution_id

        if not execution_id:
            raise ValueError("execution_id is required")

        if execution_id not in self._records:
            raise ExecutionNotFoundError(
                f"Execution not found: {execution_id}"
            )

        self._records[execution_id] = deepcopy(record)

    def get(self, execution_id: str) -> ExecutionRecord | None:

        record = self._records.get(execution_id)

        return deepcopy(record) if record else None

    def list_all(self) -> list[ExecutionRecord]:

        return [
            deepcopy(record)
            for record in self._records.values()
        ]