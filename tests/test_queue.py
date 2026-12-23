from datetime import datetime, timedelta, timezone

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


def test_task_attempt_tracking_and_max_attempts_dead_letter():

    queue = InMemoryTaskQueue(max_attempts=3)
    task = make_task("task-retry")

    queue.enqueue(task)
    assert queue.get_attempts(task.task_id) == 0

    # Attempt 1 -> reject requeues
    queue.dequeue()
    assert queue.get_attempts(task.task_id) == 1
    queue.reject(task.task_id)
    assert queue.size() == 1

    # Attempt 2 -> reject requeues
    queue.dequeue()
    assert queue.get_attempts(task.task_id) == 2
    queue.reject(task.task_id)
    assert queue.size() == 1

    # Attempt 3 -> reject hits max_attempts and moves to DLQ
    queue.dequeue()
    assert queue.get_attempts(task.task_id) == 3
    queue.reject(task.task_id)

    assert queue.size() == 0
    assert queue.in_flight_count == 0
    assert queue.get_attempts(task.task_id) == 0
    assert queue.dead_letter_queue.size() == 1

    dlq_entry = queue.dead_letter_queue.get(task.task_id)
    assert dlq_entry is not None
    assert dlq_entry.attempts == 3


def test_visibility_timeout_recovers_in_flight_task():

    current_time = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    queue = InMemoryTaskQueue(
        max_attempts=3,
        visibility_timeout_seconds=10.0,
        clock=lambda: current_time,
    )
    task = make_task("task-timeout")
    queue.enqueue(task)

    # Worker 1 dequeues and crashes before ack/reject.
    dequeued = queue.dequeue()
    assert dequeued.task_id == task.task_id
    assert queue.in_flight_count == 1
    assert queue.size() == 0

    # Before timeout: nothing recovered.
    current_time += timedelta(seconds=5)
    assert queue.recover_timed_out() == []
    assert queue.in_flight_count == 1

    # After timeout: dequeue() automatically recovers and re-leases the task.
    current_time += timedelta(seconds=6)
    re_leased = queue.dequeue()
    assert re_leased.task_id == task.task_id
    assert queue.get_attempts(task.task_id) == 2
    assert queue.in_flight_count == 1


def test_queue_and_worker_share_retry_policy():
    from app.agents.developer import DeveloperAgent
    from app.agents.registry import AgentRegistry
    from app.orchestrator.engine import Orchestrator
    from app.retry import RetryPolicy
    from app.workers import Worker

    policy = RetryPolicy(max_attempts=5, base_delay_seconds=2.0)
    queue = InMemoryTaskQueue(retry_policy=policy)
    assert queue.max_attempts == 5

    registry = AgentRegistry()
    registry.register(DeveloperAgent())
    worker = Worker("worker-001", queue=queue, orchestrator=Orchestrator(registry))
    assert worker.retry_policy is policy

    with pytest.raises(ValueError):
        InMemoryTaskQueue(max_attempts=2, retry_policy=policy)


def test_extend_lease_postpones_visibility_timeout():

    current_time = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    queue = InMemoryTaskQueue(
        visibility_timeout_seconds=10.0,
        clock=lambda: current_time,
    )
    task = make_task()
    queue.enqueue(task)
    queue.dequeue()

    current_time += timedelta(seconds=8)
    queue.extend_lease(task.task_id, attempt=1)

    current_time += timedelta(seconds=8)
    assert queue.recover_timed_out() == []

    current_time += timedelta(seconds=2)
    assert queue.recover_timed_out() == [task]


def test_stale_lease_cannot_acknowledge_or_extend_redelivered_task():

    current_time = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    queue = InMemoryTaskQueue(
        visibility_timeout_seconds=10.0,
        clock=lambda: current_time,
    )
    task = make_task()
    queue.enqueue(task)
    queue.dequeue()

    current_time += timedelta(seconds=10)
    queue.dequeue()

    with pytest.raises(TaskNotFoundError):
        queue.acknowledge(task.task_id, attempt=1)
    with pytest.raises(TaskNotFoundError):
        queue.extend_lease(task.task_id, attempt=1)
    assert queue.in_flight_count == 1

    queue.acknowledge(task.task_id, attempt=2)
    assert queue.in_flight_count == 0
