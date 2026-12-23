from dataclasses import dataclass
from datetime import datetime
import time
from typing import Callable

from app.orchestrator.engine import Orchestrator
from app.queue.base import TaskQueue
from app.queue.dead_letter import DeadLetterQueue
from app.retry.scheduler import RetryScheduler
from app.schemas.task import ExecutionRecord, TaskRequest, utc_now
from app.workers.worker import Worker


@dataclass
class Pipeline:
    """The connected queue, worker, retry and orchestration components."""

    queue: TaskQueue
    worker: Worker
    orchestrator: Orchestrator
    clock: Callable[[], datetime] = utc_now
    sleep: Callable[[float], None] = time.sleep

    @property
    def retry_scheduler(self) -> RetryScheduler:
        return self.worker.retry_scheduler

    @property
    def dead_letter_queue(self) -> DeadLetterQueue:
        return self.worker.dead_letter_queue

    def submit(self, task: TaskRequest) -> str:
        """Queue a task and return its ID."""
        self.queue.enqueue(task)
        return task.task_id

    def run_until_idle(self) -> list[ExecutionRecord]:
        """Process tasks until none are queued or waiting for a retry.

        Returns one record per attempt, so a retried task appears more
        than once. Blocks while waiting for a retry's backoff to elapse.
        """
        records: list[ExecutionRecord] = []

        while True:
            record = self.worker.process_one()
            if record is not None:
                records.append(record)
                continue

            pending = self.retry_scheduler.list_pending()
            if not pending:
                return records

            next_ready_at = min(entry.ready_at for entry in pending)
            delay = (next_ready_at - self.clock()).total_seconds()
            if delay > 0:
                self.sleep(delay)
