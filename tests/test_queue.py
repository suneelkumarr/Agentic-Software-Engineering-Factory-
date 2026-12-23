import pytest

from app.queue.errors import (
    DuplicateTaskError,
    QueueEmptyError,
    TaskNotFoundError,
)
from app.queue.in_memory import InMemoryTaskQueue
from app.schemas.task import TaskRequest

def make_task(task_id="task-001"):

    return TaskRequest(
        description="Build refund API",
        agent_name="developer",
        task_id=task_id,
    )

def test_enqueue_and_dequeue():

    queue = InMemoryTaskQueue()
    task = make_task()

    queue.enqueue(task)

    retrieved = queue.dequeue()

    assert retrieved.task_id == task.task_id
    assert queue.size() == 0
    assert queue.in_flight_count == 1

def test_duplicate_task_is_rejected():

    queue = InMemoryTaskQueue()
    task = make_task()

    queue.enqueue(task)

    with pytest.raises(DuplicateTaskError):
        queue.enqueue(task)

def test_empty_queue_raises_error():

    queue = InMemoryTaskQueue()

    with pytest.raises(QueueEmptyError):
        queue.dequeue()

def test_acknowledge_removes_task():

    queue = InMemoryTaskQueue()
    task = make_task()

    queue.enqueue(task)
    queue.dequeue()
    queue.acknowledge(task.task_id)

    assert queue.in_flight_count == 0

    # Same ID can be submitted after acknowledgement.
    queue.enqueue(task)

    assert queue.size() == 1

def test_reject_requeues_task():

    queue = InMemoryTaskQueue()
    task = make_task()

    queue.enqueue(task)
    queue.dequeue()
    queue.reject(task.task_id)

    assert queue.size() == 1
    assert queue.dequeue().task_id == task.task_id

def test_acknowledge_unknown_task_fails():

    queue = InMemoryTaskQueue()

    with pytest.raises(TaskNotFoundError):
        queue.acknowledge("unknown")

def test_reject_unknown_task_fails():

    queue = InMemoryTaskQueue()

    with pytest.raises(TaskNotFoundError):
        queue.reject("unknown")

def test_rejected_task_remains_duplicate_protected():

    queue = InMemoryTaskQueue()
    task = make_task()

    queue.enqueue(task)
    queue.dequeue()
    queue.reject(task.task_id)

    with pytest.raises(DuplicateTaskError):
        queue.enqueue(task)