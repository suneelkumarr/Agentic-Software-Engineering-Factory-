import logging
from contextlib import contextmanager
from datetime import datetime
from threading import Event, Thread
from typing import Callable, Iterator

from app.orchestrator.engine import Orchestrator
from app.queue.base import TaskQueue
from app.queue.dead_letter import DeadLetterQueue
from app.queue.errors import (
    DuplicateTaskError,
    QueueEmptyError,
    TaskNotFoundError,
)
from app.retry.policy import RetryPolicy
from app.retry.scheduler import RetryScheduler
from app.schemas.task import ExecutionRecord, TaskRequest, TaskStatus, utc_now

logger = logging.getLogger(__name__)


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

    @contextmanager
    def _keep_lease(self, task_id: str, attempt: int) -> Iterator[None]:
        """Renew the task's lease in the background while it executes."""
        timeout = getattr(self.queue, "visibility_timeout_seconds", None)
        if timeout is None:
            yield
            return

        stopped = Event()

        def renew() -> None:
            while not stopped.wait(timeout / 3):
                try:
                    self.queue.extend_lease(task_id, attempt=attempt)
                except TaskNotFoundError:
                    return

        thread = Thread(
            target=renew,
            name=f"{self.worker_id}-lease",
            daemon=True,
        )
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join()

    def _acknowledge(self, task_id: str, attempt: int) -> bool:
        """Return False if the task was redelivered to another worker."""
        try:
            self.queue.acknowledge(task_id, attempt=attempt)
        except TaskNotFoundError:
            logger.warning(
                "Worker %s lost its lease on task %s (attempt %d); "
                "leaving the outcome to the current lease holder",
                self.worker_id,
                task_id,
                attempt,
            )
            return False
        return True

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
            with self._keep_lease(task.task_id, attempt):
                result = self.orchestrator.execute(task)
        except Exception as exc:
            if self._acknowledge(task.task_id, attempt):
                self._handle_failure(
                    task=task,
                    attempt=attempt,
                    status=TaskStatus.FAILED,
                    reason=str(exc),
                    error_type=type(exc).__name__,
                    now=current_time,
                )
            raise

        if not self._acknowledge(task.task_id, attempt):
            return result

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
