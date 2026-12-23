from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Lock

from app.retry.policy import RetryPolicy
from app.schemas.task import TaskRequest, TaskStatus, utc_now


@dataclass(frozen=True)
class RetryEntry:
    task: TaskRequest
    attempt: int
    scheduled_at: datetime
    ready_at: datetime
    delay_seconds: float
    reason: str | None = None
    error_type: str | None = None

    def to_dict(self) -> dict:
        return {
            "attempt": self.attempt,
            "scheduled_at": self.scheduled_at.isoformat(),
            "ready_at": self.ready_at.isoformat(),
            "delay_seconds": self.delay_seconds,
            "reason": self.reason,
            "error_type": self.error_type,
        }


class DuplicateRetryError(ValueError):
    """Raised when a task already has a pending or claimed retry."""


class RetryScheduler:
    """Thread-safe delayed retry scheduler with atomic claim semantics."""

    def __init__(self, policy: RetryPolicy | None = None) -> None:
        self.policy = policy or RetryPolicy()
        self._entries: list[RetryEntry] = []
        self._claimed: dict[str, RetryEntry] = {}
        self._lock = Lock()

    def schedule(
        self,
        task: TaskRequest,
        attempt: int,
        reason: str | None = None,
        error_type: str | None = None,
        status: TaskStatus | None = None,
        now: datetime | None = None,
    ) -> RetryEntry:
        if not isinstance(task, TaskRequest):
            raise TypeError("task must be a TaskRequest instance")
        if not self.policy.should_retry(
            attempt, status=status, error_type=error_type
        ):
            raise ValueError(
                f"Task {task.task_id} is not eligible for retry "
                f"(attempt={attempt}, max_attempts={self.policy.max_attempts}, "
                f"error_type={error_type})"
            )

        current_time = now or utc_now()
        delay = self.policy.get_delay(attempt)
        entry = RetryEntry(
            task=task,
            attempt=attempt,
            scheduled_at=current_time,
            ready_at=current_time + timedelta(seconds=delay),
            delay_seconds=delay,
            reason=reason,
            error_type=error_type,
        )
        with self._lock:
            if task.task_id in self._claimed or any(
                existing.task.task_id == task.task_id
                for existing in self._entries
            ):
                raise DuplicateRetryError(
                    f"Retry already scheduled for task: {task.task_id}"
                )
            self._entries.append(entry)
        return entry

    def claim_ready(self, now: datetime | None = None) -> list[RetryEntry]:
        """Atomically claim ready retries; caller must confirm or release."""
        current_time = now or utc_now()
        ready: list[RetryEntry] = []
        remaining: list[RetryEntry] = []

        with self._lock:
            for entry in self._entries:
                if (
                    entry.ready_at <= current_time
                    and entry.task.task_id not in self._claimed
                ):
                    ready.append(entry)
                else:
                    remaining.append(entry)

            self._entries = remaining
            ready.sort(key=lambda item: item.ready_at)
            for entry in ready:
                self._claimed[entry.task.task_id] = entry

        return ready

    def confirm_promoted(self, task_id: str) -> None:
        """Finalize a claimed retry after it has been safely enqueued."""
        with self._lock:
            self._claimed.pop(task_id, None)

    def release_claimed(self, task_id: str) -> None:
        """Return a claimed retry to pending if enqueue failed."""
        with self._lock:
            entry = self._claimed.pop(task_id, None)
            if entry is not None:
                self._entries.append(entry)

    def pop_ready(self, now: datetime | None = None) -> list[RetryEntry]:
        ready = self.claim_ready(now=now)
        for entry in ready:
            self.confirm_promoted(entry.task.task_id)
        return ready

    def pending_count(self) -> int:
        with self._lock:
            return len(self._entries)

    def claimed_count(self) -> int:
        with self._lock:
            return len(self._claimed)

    def list_pending(self) -> tuple[RetryEntry, ...]:
        with self._lock:
            return tuple(self._entries)
