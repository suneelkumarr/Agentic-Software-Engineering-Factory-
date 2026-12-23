import pytest

from app.repositories.errors import (
    DuplicateExecutionError,
    ExecutionNotFoundError,
)
from app.repositories.in_memory import InMemoryExecutionRepository
from app.repositories.sqlite import SQLiteExecutionRepository
from app.schemas.task import ExecutionRecord, TaskStatus

def make_record():

    return ExecutionRecord(
        task_id="task-001",
        agent_name="developer",
        status=TaskStatus.PENDING,
        execution_id="execution-001",
        correlation_id="correlation-001",
    )

@pytest.fixture(params=["memory", "sqlite"])
def repository(request, tmp_path):

    if request.param == "memory":
        return InMemoryExecutionRepository()

    database_path = tmp_path / "executions.db"

    return SQLiteExecutionRepository(str(database_path))

def test_repository_creates_and_retrieves(repository):

    record = make_record()

    repository.create(record)

    stored = repository.get("execution-001")

    assert stored is not None
    assert stored.execution_id == record.execution_id
    assert stored.task_id == record.task_id
    assert stored.status == TaskStatus.PENDING

def test_repository_rejects_duplicate_execution(repository):

    record = make_record()

    repository.create(record)

    with pytest.raises(DuplicateExecutionError):
        repository.create(record)

def test_repository_updates_existing_execution(repository):

    record = make_record()
    repository.create(record)

    record.status = TaskStatus.RUNNING

    repository.update(record)

    stored = repository.get("execution-001")

    assert stored.status == TaskStatus.RUNNING

def test_repository_rejects_update_for_missing_execution(repository):

    record = make_record()

    with pytest.raises(ExecutionNotFoundError):
        repository.update(record)

def test_repository_lists_records(repository):

    repository.create(make_record())

    records = repository.list_all()

    assert len(records) == 1
    assert records[0].execution_id == "execution-001"

def test_repository_preserves_state_history(repository):

    record = make_record()

    record.state_history = [
        {
            "from_status": "PENDING",
            "to_status": "RUNNING",
            "timestamp": "2026-12-23T10:00:00+00:00",
            "reason": "Started",
        }
    ]

    repository.create(record)

    stored = repository.get("execution-001")

    assert stored.state_history == record.state_history

def test_repository_returns_none_for_unknown_execution(repository):

    assert repository.get("unknown-execution") is None

def test_repository_does_not_expose_internal_memory_record():

    repository = InMemoryExecutionRepository()
    record = make_record()

    repository.create(record)

    retrieved = repository.get("execution-001")
    retrieved.status = TaskStatus.FAILED

    stored = repository.get("execution-001")

    assert stored.status == TaskStatus.PENDING

def test_sqlite_persists_after_repository_restart(tmp_path):

    database_path = str(tmp_path / "persistent.db")

    first_repository = SQLiteExecutionRepository(database_path)
    record = make_record()
    record.workspace_path = str(tmp_path / "workspaces" / "execution-001")
    record.artifacts = [
        {
            "path": "main.py",
            "size_bytes": 12,
            "sha256": "a" * 64,
            "artifact_type": "file",
        }
    ]
    first_repository.create(record)

    # Simulate application restart with a new repository instance.
    second_repository = SQLiteExecutionRepository(database_path)

    stored = second_repository.get("execution-001")

    assert stored is not None
    assert stored.execution_id == "execution-001"
    assert stored.status == TaskStatus.PENDING
    assert stored.workspace_path == record.workspace_path
    assert stored.artifacts == record.artifacts