from dataclasses import dataclass
from datetime import datetime, timedelta

from app.retry.policy import RetryPolicy
from app.schemas.task import TaskRequest, TaskStatus, utc_now


@dataclass(frozen=True)
class RetryEntry:
    task: TaskRequest
    attempt: int
    scheduled_at: datetime
    ready_at: datetime
    reason: str | None = None
    error_type: str | None = None


class RetryScheduler:
    """Tracks delayed task retries according to a RetryPolicy."""

    def __init__(self, policy: RetryPolicy | None = None) -> None:
        self.policy = policy or RetryPolicy()
        self._entries: list[RetryEntry] = []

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
            reason=reason,
            error_type=error_type,
        )
        self._entries.append(entry)
        return entry

    def pop_ready(self, now: datetime | None = None) -> list[RetryEntry]:
        current_time = now or utc_now()
        ready: list[RetryEntry] = []
        remaining: list[RetryEntry] = []

        for entry in self._entries:
            if entry.ready_at <= current_time:
                ready.append(entry)
            else:
                remaining.append(entry)

        self._entries = remaining
        ready.sort(key=lambda item: item.ready_at)
        return ready

    def pending_count(self) -> int:
        return len(self._entries)

    def list_pending(self) -> tuple[RetryEntry, ...]:
        return tuple(self._entries)
