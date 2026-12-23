from collections import deque
from threading import Lock

from app.queue.base import TaskQueue
from app.queue.errors import (
    DuplicateTaskError,
    QueueEmptyError,
    TaskNotFoundError,
)
from app.schemas.task import TaskRequest

class InMemoryTaskQueue(TaskQueue):

    def __init__(self):

        self._pending = deque()
        self._in_flight = {}
        self._known_ids = set()
        self._lock = Lock()

    def enqueue(self, task: TaskRequest) -> None:

        with self._lock:

            if task.task_id in self._known_ids:
                raise DuplicateTaskError(
                    f"Duplicate task: {task.task_id}"
                )

            self._pending.append(task)
            self._known_ids.add(task.task_id)

    def dequeue(self) -> TaskRequest:

        with self._lock:

            if not self._pending:
                raise QueueEmptyError("Task queue is empty")

            task = self._pending.popleft()
            self._in_flight[task.task_id] = task

            return task

    def acknowledge(self, task_id: str) -> None:

        with self._lock:

            if task_id not in self._in_flight:
                raise TaskNotFoundError(
                    f"Task not in flight: {task_id}"
                )

            del self._in_flight[task_id]
            self._known_ids.remove(task_id)

    def reject(self, task_id: str) -> None:

        with self._lock:

            task = self._in_flight.get(task_id)

            if task is None:
                raise TaskNotFoundError(
                    f"Task not in flight: {task_id}"
                )

            del self._in_flight[task_id]

            # Return rejected task to the front of the queue.
            self._pending.appendleft(task)

    def size(self) -> int:

        with self._lock:
            return len(self._pending)

    @property
    def in_flight_count(self) -> int:

        with self._lock:
            return len(self._in_flight)