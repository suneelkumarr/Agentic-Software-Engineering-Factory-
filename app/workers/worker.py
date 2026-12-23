from datetime import datetime
from typing import Callable

from app.orchestrator.engine import Orchestrator
from app.queue.base import TaskQueue
from app.queue.dead_letter import DeadLetterQueue
from app.queue.errors import QueueEmptyError
from app.retry.policy import RetryPolicy
from app.retry.scheduler import RetryScheduler
from app.schemas.task import ExecutionRecord, TaskStatus, utc_now


class Worker:

    def __init__(
        self,
        worker_id: str,
        queue: TaskQueue,
        orchestrator: Orchestrator,
        retry_policy: RetryPolicy | None = None,
        retry_scheduler: RetryScheduler | None = None,
        dead_letter_queue: DeadLetterQueue | None = None,
        clock: Callable[[], datetime] = utc_now,
    ):
        if not worker_id or not worker_id.strip():
            raise ValueError("worker_id cannot be empty")

        self.worker_id = worker_id
        self.queue = queue
        self.orchestrator = orchestrator
        self.retry_policy = retry_policy or RetryPolicy()
        self.retry_scheduler = retry_scheduler or RetryScheduler(
            self.retry_policy
        )
        self.dead_letter_queue = (
            dead_letter_queue
            or getattr(queue, "dead_letter_queue", None)
            or DeadLetterQueue()
        )
        self._clock = clock
        self._attempt_counts: dict[str, int] = {}

    def get_attempts(self, task_id: str) -> int:
        return self._attempt_counts.get(task_id, 0)

    def promote_ready_retries(self, now: datetime | None = None) -> int:
        ready_entries = self.retry_scheduler.pop_ready(
            now=now or self._clock()
        )
        for entry in ready_entries:
            self.queue.enqueue(entry.task)
        return len(ready_entries)

    def process_one(
        self,
        now: datetime | None = None,
    ) -> ExecutionRecord | None:
        current_time = now or self._clock()
        self.promote_ready_retries(now=current_time)

        try:
            task = self.queue.dequeue()
        except QueueEmptyError:
            return None

        attempt = self._attempt_counts.get(task.task_id, 0) + 1
        self._attempt_counts[task.task_id] = attempt

        try:
            result = self.orchestrator.execute(task)
        except Exception:
            # Dispatch failed unexpectedly; return task to queue.
            self.queue.reject(task.task_id)
            raise

        self.queue.acknowledge(task.task_id)

        if result.status in {TaskStatus.DONE, TaskStatus.NO_OP}:
            self._attempt_counts.pop(task.task_id, None)
            return result

        if self.retry_policy.should_retry(
            attempt=attempt,
            status=result.status,
            error_type=result.error_type,
        ):
            self.retry_scheduler.schedule(
                task=task,
                attempt=attempt,
                reason=result.error,
                error_type=result.error_type,
                status=result.status,
                now=current_time,
            )
            return result

        self._attempt_counts.pop(task.task_id, None)
        self.dead_letter_queue.add(
            task=task,
            reason=result.error or f"Task ended with status {result.status.value}",
            attempts=attempt,
            error_type=result.error_type,
        )
        return result
