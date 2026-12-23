from dataclasses import dataclass
from datetime import datetime
from threading import Lock

from app.queue.errors import DuplicateTaskError, TaskNotFoundError
from app.schemas.task import TaskRequest, utc_now


@dataclass(frozen=True)
class DeadLetterEntry:
    task: TaskRequest
    reason: str
    failed_at: datetime
    attempts: int = 1
    error_type: str | None = None


class DeadLetterQueue:
    """Thread-safe store for tasks that exhausted retries or failed fatally."""

    def __init__(self) -> None:
        self._entries: dict[str, DeadLetterEntry] = {}
        self._lock = Lock()

    def add(
        self,
        task: TaskRequest,
        reason: str,
        attempts: int = 1,
        error_type: str | None = None,
        allow_overwrite: bool = False,
    ) -> DeadLetterEntry:
        if not isinstance(task, TaskRequest):
            raise TypeError("task must be a TaskRequest instance")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason cannot be empty")
        if not isinstance(attempts, int) or isinstance(attempts, bool):
            raise TypeError("attempts must be an integer")
        if attempts < 1:
            raise ValueError("attempts must be at least 1")

        entry = DeadLetterEntry(
            task=task,
            reason=reason.strip(),
            failed_at=utc_now(),
            attempts=attempts,
            error_type=error_type,
        )
        with self._lock:
            if not allow_overwrite and task.task_id in self._entries:
                raise DuplicateTaskError(
                    f"Task already in dead-letter queue: {task.task_id}"
                )
            self._entries[task.task_id] = entry
        return entry

    def get(self, task_id: str) -> DeadLetterEntry | None:
        with self._lock:
            return self._entries.get(task_id)

    def list_all(self) -> list[DeadLetterEntry]:
        with self._lock:
            return list(self._entries.values())

    def requeue(self, task_id: str) -> TaskRequest:
        """Remove a task and return it, ready to enqueue with fresh retries."""
        with self._lock:
            entry = self._entries.pop(task_id, None)
        if entry is None:
            raise TaskNotFoundError(
                f"Task not found in dead-letter queue: {task_id}"
            )
        entry.task.attempt = 0
        return entry.task

    def remove(self, task_id: str) -> None:
        with self._lock:
            if task_id not in self._entries:
                raise TaskNotFoundError(
                    f"Task not found in dead-letter queue: {task_id}"
                )
            del self._entries[task_id]

    def size(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
