from datetime import datetime, timedelta, timezone

import pytest

from app.retry import DuplicateRetryError, RetryPolicy, RetryScheduler
from app.schemas.task import TaskRequest, TaskStatus


def test_retry_policy_defaults_and_exponential_backoff():
    policy = RetryPolicy()

    assert policy.max_attempts == 3
    assert policy.get_delay(1) == 5.0
    assert policy.get_delay(2) == 10.0


def test_retry_policy_backoff_cap():
    policy = RetryPolicy(
        max_attempts=5,
        base_delay_seconds=5.0,
        backoff_factor=2.0,
        max_delay_seconds=12.0,
    )

    assert policy.get_delay(1) == 5.0
    assert policy.get_delay(2) == 10.0
    assert policy.get_delay(3) == 12.0
    assert policy.get_delay(4) == 12.0


def test_retry_policy_classifies_retryable_and_permanent_errors():
    policy = RetryPolicy(max_attempts=3)

    # Retryable execution failures up to max_attempts
    assert policy.should_retry(1, TaskStatus.FAILED, "RuntimeError") is True
    assert policy.should_retry(2, TaskStatus.FAILED, "KeyError") is True
    assert policy.should_retry(3, TaskStatus.FAILED, "RuntimeError") is False

    # Permanent failures never retry
    assert policy.should_retry(1, TaskStatus.BLOCKED, "AgentNotFoundError") is False
    assert policy.should_retry(1, TaskStatus.FAILED, "AgentValidationError") is False
    assert policy.should_retry(1, TaskStatus.FAILED, "AgentUnavailableError") is False
    assert policy.should_retry(1, TaskStatus.DONE) is False

    # Unknown error types fail closed by default
    assert policy.should_retry(1, TaskStatus.FAILED, "UnknownFatalError") is False
    assert policy.should_retry(1, TaskStatus.FAILED, None) is False

    permissive = RetryPolicy(max_attempts=3, fail_closed_on_unknown_error=False)
    assert permissive.should_retry(1, TaskStatus.FAILED, "UnknownFatalError") is True


def test_retry_policy_validates_parameters():
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=0)

    with pytest.raises(ValueError):
        RetryPolicy(base_delay_seconds=-1.0)

    with pytest.raises(ValueError):
        RetryPolicy(backoff_factor=0.5)

    with pytest.raises(TypeError):
        RetryPolicy(max_attempts=True)  # type: ignore[arg-type]


def test_retry_scheduler_schedules_and_pops_ready_tasks():
    policy = RetryPolicy(max_attempts=3, base_delay_seconds=5.0, backoff_factor=2.0)
    scheduler = RetryScheduler(policy)

    base_time = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
    t1 = TaskRequest("Task 1", "developer")
    t2 = TaskRequest("Task 2", "developer")

    e1 = scheduler.schedule(t1, attempt=1, reason="first failure", now=base_time)
    e2 = scheduler.schedule(t2, attempt=2, reason="second failure", now=base_time)

    assert e1.ready_at == base_time + timedelta(seconds=5)
    assert e2.ready_at == base_time + timedelta(seconds=10)
    assert scheduler.pending_count() == 2

    assert scheduler.pop_ready(now=base_time + timedelta(seconds=4)) == []
    ready_first = scheduler.pop_ready(now=base_time + timedelta(seconds=5))
    assert [item.task for item in ready_first] == [t1]
    assert scheduler.pending_count() == 1

    ready_second = scheduler.pop_ready(now=base_time + timedelta(seconds=10))
    assert [item.task for item in ready_second] == [t2]
    assert scheduler.pending_count() == 0


def test_retry_scheduler_rejects_exhausted_or_permanent_failures():
    policy = RetryPolicy(max_attempts=3)
    scheduler = RetryScheduler(policy)
    task = TaskRequest("Task 1", "developer")

    with pytest.raises(ValueError):
        scheduler.schedule(task, attempt=3, status=TaskStatus.FAILED)

    with pytest.raises(ValueError):
        scheduler.schedule(
            task,
            attempt=1,
            status=TaskStatus.BLOCKED,
            error_type="AgentNotFoundError",
        )


def test_retry_scheduler_rejects_duplicate_pending_or_claimed_task():
    policy = RetryPolicy(max_attempts=3)
    scheduler = RetryScheduler(policy)
    now = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
    task = TaskRequest("Dup retry", "developer")

    scheduler.schedule(
        task,
        attempt=1,
        status=TaskStatus.FAILED,
        error_type="RuntimeError",
        now=now,
    )

    with pytest.raises(DuplicateRetryError):
        scheduler.schedule(
            task,
            attempt=1,
            status=TaskStatus.FAILED,
            error_type="RuntimeError",
            now=now,
        )

    # Also protected while claimed
    claimed = scheduler.claim_ready(now=now + timedelta(seconds=5))
    assert len(claimed) == 1

    with pytest.raises(DuplicateRetryError):
        scheduler.schedule(
            task,
            attempt=2,
            status=TaskStatus.FAILED,
            error_type="RuntimeError",
            now=now + timedelta(seconds=5),
        )

    scheduler.confirm_promoted(task.task_id)
