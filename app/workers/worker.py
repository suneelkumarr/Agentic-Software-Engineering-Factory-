from app.orchestrator.engine import Orchestrator
from app.queue.base import TaskQueue
from app.queue.errors import QueueEmptyError
from app.schemas.task import ExecutionRecord

class Worker:

    def __init__(
        self,
        worker_id: str,
        queue: TaskQueue,
        orchestrator: Orchestrator,
    ):

        if not worker_id or not worker_id.strip():
            raise ValueError("worker_id cannot be empty")

        self.worker_id = worker_id
        self.queue = queue
        self.orchestrator = orchestrator

    def process_one(self) -> ExecutionRecord | None:

        try:
            task = self.queue.dequeue()
        except QueueEmptyError:
            return None

        try:
            result = self.orchestrator.execute(task)

        except Exception:
            # Dispatch failed unexpectedly.
            self.queue.reject(task.task_id)
            raise

        self.queue.acknowledge(task.task_id)

        return result