"""End-to-end tests: queue -> worker -> orchestrator -> workspace -> SQLite."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

import pytest

from app.agents.base import BaseAgent
from app.agents.developer import DeveloperAgent
from app.main import create_application
from app.models import FakeModel, ModelConfigurationError
from app.repositories.sqlite import SQLiteExecutionRepository
from app.schemas.task import AgentResult, TaskRequest, TaskStatus
from tests.support import CompletingAgent


class FlakyAgent(BaseAgent):
    """Raises a retryable error a set number of times, then writes a file."""

    def __init__(self, failures: int):
        super().__init__(name="flaky", description="Fails, then succeeds")
        self.failures = failures
        self.calls = 0

    def execute(self, task, context):
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError(f"Transient failure {self.calls}")

        (context.workspace_path / "result.txt").write_text("ok")
        return AgentResult(status=TaskStatus.DONE)


class FakeTime:

    def __init__(self):
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)


def create_pipeline(tmp_path, agents=None, fake_time=None):
    fake_time = fake_time or FakeTime()
    return create_application(
        database_path=tmp_path / "data" / "executions.db",
        workspace_root=tmp_path / "workspaces",
        agents=agents,
        clock=fake_time.clock,
        sleep=fake_time.sleep,
    )


def test_sample_task_runs_end_to_end_and_saves_artifact(tmp_path):
    answer = {
        "summary": "Refunds",
        "files": [
            {
                "path": "refund.py",
                "content": "def refund(paid):\n    return -paid\n",
            },
            {
                "path": "test_refund.py",
                "content": (
                    "from refund import refund\n\n"
                    "def test_refund():\n    assert refund(5) == -5\n"
                ),
            },
        ],
    }
    developer = DeveloperAgent(FakeModel([json.dumps(answer)]))
    pipeline = create_pipeline(tmp_path, [developer])

    task_id = pipeline.submit(TaskRequest("Build refund API", "developer"))
    assert pipeline.queue.size() == 1

    records = pipeline.run_until_idle()

    assert [r.status for r in records] == [TaskStatus.DONE]
    record = records[0]
    assert record.task_id == task_id
    assert pipeline.queue.size() == 0
    assert pipeline.queue.in_flight_count == 0
    assert pipeline.dead_letter_queue.size() == 0

    # The artifacts on disk match what was recorded.
    workspace = Path(record.workspace_path)
    assert workspace == (
        tmp_path / "workspaces" / record.execution_id
    ).resolve()
    assert [a["path"] for a in record.artifacts] == [
        "refund.py",
        "test_refund.py",
    ]
    for artifact in record.artifacts:
        content = (workspace / artifact["path"]).read_bytes()
        assert artifact["sha256"] == hashlib.sha256(content).hexdigest()

    manifest = json.loads((workspace / "artifact_manifest.json").read_text())
    assert manifest["artifacts"] == record.artifacts

    # A new repository on the same file sees the finished execution.
    reopened = SQLiteExecutionRepository(
        str(tmp_path / "data" / "executions.db")
    )
    assert reopened.get(record.execution_id) == record


def test_failed_task_is_retried_in_a_new_workspace(tmp_path):
    fake_time = FakeTime()
    pipeline = create_pipeline(tmp_path, [FlakyAgent(1)], fake_time)

    pipeline.submit(TaskRequest("Flaky work", "flaky"))
    records = pipeline.run_until_idle()

    assert [r.status for r in records] == [TaskStatus.FAILED, TaskStatus.DONE]
    assert fake_time.sleeps == [5.0]
    assert records[0].workspace_path != records[1].workspace_path
    assert [a["path"] for a in records[1].artifacts] == ["result.txt"]
    assert len(pipeline.orchestrator.repository.list_all()) == 2
    assert pipeline.dead_letter_queue.size() == 0


def test_task_is_dead_lettered_when_retries_run_out(tmp_path):
    fake_time = FakeTime()
    pipeline = create_pipeline(tmp_path, [FlakyAgent(99)], fake_time)

    task_id = pipeline.submit(TaskRequest("Hopeless work", "flaky"))
    records = pipeline.run_until_idle()

    assert [r.status for r in records] == [TaskStatus.FAILED] * 3
    assert fake_time.sleeps == [5.0, 10.0]
    entry = pipeline.dead_letter_queue.get(task_id)
    assert entry.attempts == 3
    assert entry.error_type == "RuntimeError"


def test_blocked_task_does_not_stop_the_next_one(tmp_path):
    fake_time = FakeTime()
    pipeline = create_pipeline(tmp_path, [CompletingAgent()], fake_time)

    blocked_id = pipeline.submit(TaskRequest("Scan it", "security"))
    pipeline.submit(TaskRequest("Build it", "developer"))
    records = pipeline.run_until_idle()

    assert [r.status for r in records] == [
        TaskStatus.BLOCKED,
        TaskStatus.DONE,
    ]
    assert fake_time.sleeps == []
    assert pipeline.dead_letter_queue.get(blocked_id).attempts == 1


def test_default_developer_agent_uses_the_configured_model(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("MODEL_PROVIDER", raising=False)
    pipeline = create_pipeline(tmp_path)
    pipeline.submit(TaskRequest("Build it", "developer"))
    assert pipeline.run_until_idle()[0].status == TaskStatus.BLOCKED

    monkeypatch.setenv("MODEL_PROVIDER", "unknown")
    with pytest.raises(ModelConfigurationError):
        create_pipeline(tmp_path)
