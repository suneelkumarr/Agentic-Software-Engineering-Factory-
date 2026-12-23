from app.agents.developer import DeveloperAgent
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