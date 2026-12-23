import pytest

from app.queue.dead_letter import DeadLetterQueue
from app.queue.errors import DuplicateTaskError, TaskNotFoundError
from app.queue.in_memory import InMemoryTaskQueue
from app.schemas.task import TaskRequest


def test_dead_letter_queue_add_get_list_and_requeue():
    dlq = DeadLetterQueue()
    task = TaskRequest("Failing task", "developer")

    entry = dlq.add(task, reason="Max retries exceeded", attempts=3, error_type="RuntimeError")

    assert dlq.size() == 1
    assert dlq.get(task.task_id) == entry
    assert dlq.list_all() == [entry]

    requeued = dlq.requeue(task.task_id)
    assert requeued is task
    assert dlq.size() == 0
    assert dlq.get(task.task_id) is None


def test_dead_letter_queue_missing_task_raises():
    dlq = DeadLetterQueue()

    with pytest.raises(TaskNotFoundError):
        dlq.requeue("missing-id")

    with pytest.raises(TaskNotFoundError):
        dlq.remove("missing-id")


def test_dead_letter_queue_validates_inputs():
    dlq = DeadLetterQueue()
    task = TaskRequest("Task", "developer")

    with pytest.raises(TypeError):
        dlq.add("not-a-task", reason="bad")  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        dlq.add(task, reason="   ")

    with pytest.raises(ValueError):
        dlq.add(task, reason="bad", attempts=0)


def test_in_memory_queue_moves_rejected_task_to_dead_letter():
    queue = InMemoryTaskQueue()
    task = TaskRequest("Fatal task", "developer")

    queue.enqueue(task)
    dequeued = queue.dequeue()
    assert dequeued is task

    queue.reject(
        task.task_id,
        reason="Unrecoverable error",
        dead_letter=True,
        error_type="RuntimeError",
    )

    assert queue.size() == 0
    assert queue.in_flight_count == 0
    assert queue.dead_letter_queue.size() == 1

    entry = queue.dead_letter_queue.get(task.task_id)
    assert entry is not None
    assert entry.reason == "Unrecoverable error"
    assert entry.attempts == 1
    assert entry.error_type == "RuntimeError"

    # Task can be re-enqueued after being dead-lettered.
    requeued = queue.dead_letter_queue.requeue(task.task_id)
    queue.enqueue(requeued)
    assert queue.size() == 1


def test_dead_letter_queue_rejects_duplicate_by_default():
    dlq = DeadLetterQueue()
    task = TaskRequest("Dup task", "developer")

    dlq.add(task, reason="First failure")

    with pytest.raises(DuplicateTaskError):
        dlq.add(task, reason="Second failure")

    overwritten = dlq.add(task, reason="Second failure", allow_overwrite=True)
    assert overwritten.reason == "Second failure"
