from datetime import datetime
from typing import Callable

from app.orchestrator.engine import Orchestrator
from app.queue.base import TaskQueue
from app.queue.dead_letter import DeadLetterQueue
from app.queue.errors import DuplicateTaskError, QueueEmptyError
from app.retry.policy import RetryPolicy
from app.retry.scheduler import RetryScheduler
from app.schemas.task import ExecutionRecord, TaskRequest, TaskStatus, utc_now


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
        self.retry_policy = (
            retry_policy
            or getattr(queue, "retry_policy", None)
            or RetryPolicy()
        )
        self.retry_scheduler = retry_scheduler or RetryScheduler(
            self.retry_policy
        )
        self.dead_letter_queue = (
            dead_letter_queue
            or getattr(queue, "dead_letter_queue", None)
            or DeadLetterQueue()
        )
        self._clock = clock

    def promote_ready_retries(self, now: datetime | None = None) -> int:
        claimed_entries = self.retry_scheduler.claim_ready(
            now=now or self._clock()
        )
        promoted = 0

        for entry in claimed_entries:
            try:
                self.queue.enqueue(entry.task)
                self.retry_scheduler.confirm_promoted(entry.task.task_id)
                promoted += 1
            except DuplicateTaskError:
                # Task is already queued; clear the claim.
                self.retry_scheduler.confirm_promoted(entry.task.task_id)
            except Exception:
                # Preserve the retry entry if enqueue fails.
                self.retry_scheduler.release_claimed(entry.task.task_id)
                raise

        return promoted

    def _handle_failure(
        self,
        task: TaskRequest,
        attempt: int,
        status: TaskStatus,
        reason: str | None,
        error_type: str | None,
        now: datetime,
    ) -> None:
        if self.retry_policy.should_retry(
            attempt=attempt,
            status=status,
            error_type=error_type,
        ):
            entry = self.retry_scheduler.schedule(
                task=task,
                attempt=attempt,
                reason=reason,
                error_type=error_type,
                status=status,
                now=now,
            )
            task.retry_history.append(entry.to_dict())
            return

        self.dead_letter_queue.add(
            task=task,
            reason=reason or f"Task ended with status {status.value}",
            attempts=attempt,
            error_type=error_type,
        )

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

        if task.attempt < 1:
            task.attempt = 1
        attempt = task.attempt

        try:
            result = self.orchestrator.execute(task)
        except Exception as exc:
            self.queue.acknowledge(task.task_id)
            self._handle_failure(
                task=task,
                attempt=attempt,
                status=TaskStatus.FAILED,
                reason=str(exc),
                error_type=type(exc).__name__,
                now=current_time,
            )
            raise

        self.queue.acknowledge(task.task_id)

        if result.status in {TaskStatus.DONE, TaskStatus.NO_OP}:
            return result

        self._handle_failure(
            task=task,
            attempt=attempt,
            status=result.status,
            reason=result.error,
            error_type=result.error_type,
            now=current_time,
        )
        return result
