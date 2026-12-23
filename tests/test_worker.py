from datetime import datetime, timedelta, timezone

from app.agents.developer import DeveloperAgent
from app.agents.errors import AgentValidationError
from app.agents.registry import AgentRegistry
from app.orchestrator.engine import Orchestrator
from app.queue.in_memory import InMemoryTaskQueue
from app.schemas.task import TaskRequest, TaskStatus
from app.workers.worker import Worker

def create_worker():

    registry = AgentRegistry()
    registry.register(DeveloperAgent())

    orchestrator = Orchestrator(registry)
    queue = InMemoryTaskQueue()

    worker = Worker(
        worker_id="worker-001",
        queue=queue,
        orchestrator=orchestrator,
    )

    return worker, queue

def test_worker_processes_task():

    worker, queue = create_worker()

    task = TaskRequest(
        "Build refund API",
        "developer",
    )

    queue.enqueue(task)

    result = worker.process_one()

    assert result.status == TaskStatus.DONE
    assert queue.size() == 0
    assert queue.in_flight_count == 0

def test_worker_returns_none_when_queue_empty():

    worker, _ = create_worker()

    assert worker.process_one() is None

def test_worker_acknowledges_failed_execution():

    worker, queue = create_worker()

    task = TaskRequest(
        "Unknown agent task",
        "security",
    )

    queue.enqueue(task)

    result = worker.process_one()

    assert result.status == TaskStatus.BLOCKED
    assert queue.size() == 0
    assert queue.in_flight_count == 0
    assert worker.dead_letter_queue.size() == 1


def test_worker_retries_with_backoff_then_moves_to_dead_letter():

    class FailingAgent(DeveloperAgent):
        def execute(self, task, context):
            raise RuntimeError("Transient execution failure")

    current_time = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    registry = AgentRegistry()
    registry.register(FailingAgent())

    orchestrator = Orchestrator(registry)
    queue = InMemoryTaskQueue(clock=lambda: current_time)
    worker = Worker(
        worker_id="worker-001",
        queue=queue,
        orchestrator=orchestrator,
        clock=lambda: current_time,
    )

    task = TaskRequest("Retryable task", "developer")
    queue.enqueue(task)

    # Attempt 1 fails -> delayed retry scheduled for +5s
    r1 = worker.process_one()
    assert r1.status == TaskStatus.FAILED
    assert worker.retry_scheduler.pending_count() == 1
    assert worker.dead_letter_queue.size() == 0
    assert queue.size() == 0

    # At +4s: not yet ready
    current_time += timedelta(seconds=4)
    assert worker.process_one() is None
    assert worker.retry_scheduler.pending_count() == 1

    # At +5s: Attempt 2 runs and fails -> delayed retry scheduled for +10s
    current_time += timedelta(seconds=1)
    r2 = worker.process_one()
    assert r2.status == TaskStatus.FAILED
    assert worker.retry_scheduler.pending_count() == 1
    assert worker.dead_letter_queue.size() == 0

    # At +14s (+9s after attempt 2): not yet ready
    current_time += timedelta(seconds=9)
    assert worker.process_one() is None

    # At +15s (+10s after attempt 2): Attempt 3 runs, fails, and moves to DLQ
    current_time += timedelta(seconds=1)
    r3 = worker.process_one()
    assert r3.status == TaskStatus.FAILED
    assert worker.retry_scheduler.pending_count() == 0
    assert worker.dead_letter_queue.size() == 1

    dlq_entry = worker.dead_letter_queue.get(task.task_id)
    assert dlq_entry is not None
    assert dlq_entry.attempts == 3
    assert dlq_entry.error_type == "RuntimeError"


def test_worker_does_not_retry_validation_error():

    class RejectingAgent(DeveloperAgent):
        def validate(self, task, context):
            raise AgentValidationError("Invalid payload for agent")

    registry = AgentRegistry()
    registry.register(RejectingAgent())

    orchestrator = Orchestrator(registry)
    queue = InMemoryTaskQueue()
    worker = Worker(
        worker_id="worker-001",
        queue=queue,
        orchestrator=orchestrator,
    )

    task = TaskRequest("Invalid task", "developer")
    queue.enqueue(task)

    result = worker.process_one()

    assert result.status == TaskStatus.BLOCKED
    assert result.error_type == "AgentValidationError"
    assert worker.retry_scheduler.pending_count() == 0
    assert worker.dead_letter_queue.size() == 1

    dlq_entry = worker.dead_letter_queue.get(task.task_id)
    assert dlq_entry is not None
    assert dlq_entry.attempts == 1
    assert dlq_entry.error_type == "AgentValidationError"