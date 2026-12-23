from collections import deque
from datetime import datetime
from threading import Lock
from typing import Callable

from app.queue.base import TaskQueue
from app.queue.dead_letter import DeadLetterEntry, DeadLetterQueue
from app.queue.errors import (
    DuplicateTaskError,
    QueueEmptyError,
    TaskNotFoundError,
)
from app.retry.policy import RetryPolicy
from app.schemas.task import TaskRequest, utc_now


class InMemoryTaskQueue(TaskQueue):

    def __init__(
        self,
        dead_letter_queue: DeadLetterQueue | None = None,
        max_attempts: int | None = None,
        visibility_timeout_seconds: float | None = 30.0,
        clock: Callable[[], datetime] = utc_now,
        retry_policy: RetryPolicy | None = None,
    ):
        if retry_policy is not None and not isinstance(
            retry_policy, RetryPolicy
        ):
            raise TypeError("retry_policy must be a RetryPolicy or None")

        if max_attempts is not None:
            if not isinstance(max_attempts, int) or isinstance(
                max_attempts, bool
            ):
                raise TypeError("max_attempts must be an integer")
            if max_attempts < 1:
                raise ValueError("max_attempts must be at least 1")
            if (
                retry_policy is not None
                and max_attempts != retry_policy.max_attempts
            ):
                raise ValueError(
                    "max_attempts conflicts with retry_policy.max_attempts"
                )

        if visibility_timeout_seconds is not None:
            if isinstance(visibility_timeout_seconds, bool) or not isinstance(
                visibility_timeout_seconds, (int, float)
            ):
                raise TypeError(
                    "visibility_timeout_seconds must be a number or None"
                )
            if visibility_timeout_seconds <= 0:
                raise ValueError(
                    "visibility_timeout_seconds must be greater than 0"
                )

        self.retry_policy = retry_policy or RetryPolicy(
            max_attempts=max_attempts if max_attempts is not None else 3
        )
        self._pending = deque()
        self._in_flight: dict[str, TaskRequest] = {}
        self._in_flight_since: dict[str, datetime] = {}
        self._known_ids: set[str] = set()
        self._attempts: dict[str, int] = {}
        self._lock = Lock()
        self.dead_letter_queue = dead_letter_queue or DeadLetterQueue()
        self.max_attempts = self.retry_policy.max_attempts
        self.visibility_timeout_seconds = visibility_timeout_seconds
        self._clock = clock

    def _move_to_dlq_locked(
        self,
        task: TaskRequest,
        reason: str,
        error_type: str | None = None,
    ) -> DeadLetterEntry:
        attempts = self._attempts.pop(task.task_id, 1)
        self._known_ids.discard(task.task_id)
        return self.dead_letter_queue.add(
            task=task,
            reason=reason,
            attempts=attempts,
            error_type=error_type,
        )

    def _recover_timed_out_locked(
        self,
        timeout_seconds: float,
        now: datetime,
    ) -> list[TaskRequest]:
        expired_ids = [
            task_id
            for task_id, leased_at in self._in_flight_since.items()
            if (now - leased_at).total_seconds() >= timeout_seconds
        ]

        recovered: list[TaskRequest] = []
        for task_id in expired_ids:
            task = self._in_flight.pop(task_id)
            self._in_flight_since.pop(task_id, None)
            attempts = self._attempts.get(task_id, 1)

            if attempts >= self.max_attempts:
                self._move_to_dlq_locked(
                    task=task,
                    reason="Visibility timeout exceeded; max attempts reached",
                    error_type="VisibilityTimeoutError",
                )
            else:
                self._pending.append(task)
                recovered.append(task)

        return recovered

    def enqueue(self, task: TaskRequest) -> None:
        with self._lock:
            if task.task_id in self._known_ids:
                raise DuplicateTaskError(
                    f"Duplicate task: {task.task_id}"
                )

            self._pending.append(task)
            self._known_ids.add(task.task_id)
            self._attempts.setdefault(task.task_id, task.attempt)

    def dequeue(self) -> TaskRequest:
        with self._lock:
            if self.visibility_timeout_seconds is not None:
                self._recover_timed_out_locked(
                    timeout_seconds=float(self.visibility_timeout_seconds),
                    now=self._clock(),
                )

            if not self._pending:
                raise QueueEmptyError("Task queue is empty")

            task = self._pending.popleft()
            self._in_flight[task.task_id] = task
            self._in_flight_since[task.task_id] = self._clock()
            next_attempt = max(
                self._attempts.get(task.task_id, 0),
                task.attempt,
            ) + 1
            self._attempts[task.task_id] = next_attempt
            task.attempt = next_attempt

            return task

    def _require_lease_locked(
        self,
        task_id: str,
        attempt: int | None,
    ) -> None:
        if task_id not in self._in_flight:
            raise TaskNotFoundError(
                f"Task not in flight: {task_id}"
            )
        # Each delivery increments the attempt, so it identifies the lease.
        if attempt is not None and attempt != self._attempts.get(task_id):
            raise TaskNotFoundError(
                f"Lease lost for task: {task_id} (attempt {attempt})"
            )

    def extend_lease(self, task_id: str, attempt: int | None = None) -> None:
        with self._lock:
            self._require_lease_locked(task_id, attempt)
            self._in_flight_since[task_id] = self._clock()

    def acknowledge(self, task_id: str, attempt: int | None = None) -> None:
        with self._lock:
            self._require_lease_locked(task_id, attempt)

            del self._in_flight[task_id]
            self._in_flight_since.pop(task_id, None)
            self._known_ids.remove(task_id)
            self._attempts.pop(task_id, None)

    def reject(
        self,
        task_id: str,
        reason: str | None = None,
        dead_letter: bool = False,
        error_type: str | None = None,
    ) -> None:
        with self._lock:
            task = self._in_flight.get(task_id)

            if task is None:
                raise TaskNotFoundError(
                    f"Task not in flight: {task_id}"
                )

            del self._in_flight[task_id]
            self._in_flight_since.pop(task_id, None)

            attempts = self._attempts.get(task_id, 1)
            if dead_letter or attempts >= self.max_attempts:
                self._move_to_dlq_locked(
                    task=task,
                    reason=reason or (
                        "Max attempts reached"
                        if attempts >= self.max_attempts and not dead_letter
                        else "Task rejected to dead-letter queue"
                    ),
                    error_type=error_type,
                )
                return

            # Return rejected task to the front of the queue.
            self._pending.appendleft(task)

    def move_to_dead_letter(
        self,
        task_id: str,
        reason: str,
        error_type: str | None = None,
    ) -> DeadLetterEntry:
        with self._lock:
            task = self._in_flight.get(task_id)
            if task is None:
                raise TaskNotFoundError(
                    f"Task not in flight: {task_id}"
                )

            del self._in_flight[task_id]
            self._in_flight_since.pop(task_id, None)
            return self._move_to_dlq_locked(
                task=task,
                reason=reason,
                error_type=error_type,
            )

    def recover_timed_out(
        self,
        timeout_seconds: float | None = None,
        now: datetime | None = None,
    ) -> list[TaskRequest]:
        effective_timeout = (
            timeout_seconds
            if timeout_seconds is not None
            else self.visibility_timeout_seconds
        )
        if effective_timeout is None:
            return []
        if effective_timeout <= 0:
            raise ValueError("timeout_seconds must be greater than 0")

        with self._lock:
            return self._recover_timed_out_locked(
                timeout_seconds=float(effective_timeout),
                now=now or self._clock(),
            )

    def get_attempts(self, task_id: str) -> int:
        with self._lock:
            return self._attempts.get(task_id, 0)

    def size(self) -> int:
        with self._lock:
            return len(self._pending)

    @property
    def in_flight_count(self) -> int:
        with self._lock:
            return len(self._in_flight)
