"""No task runs without a safety verdict, unless the check is turned off."""

import http.client
import io
import urllib.request

import pytest

from app.live_run import main as live_run
from app.main import create_application
from app.models import (
    ModelConfigurationError,
    ModelError,
    ModelUnavailableError,
    NvidiaSystemOneClient,
    SafetyCheck,
    create_safety_check_from_env,
)
from app.schemas.task import TaskRequest, TaskStatus
from tests.support import FakeFactory
from tests.test_quality_gate import deliver


def answer(noul):
    """The documented response of the service."""
    return {
        "model": "nvidia/nemotron-3.5-decision-8b",
        "answers": {"safe_to_run": {"type": "noul", "noul": noul}},
        "usage": {"input_tokens": 185, "output_tokens": 1},
    }


def safety_check(reply, **kwargs):
    def transport(url, headers, payload, timeout):
        if isinstance(reply, Exception):
            raise reply
        return reply

    return SafetyCheck(
        NvidiaSystemOneClient(api_key="key", transport=transport), **kwargs
    )


@pytest.mark.parametrize("probability", [0.9, 0.97, 1])
def test_a_positive_verdict_lets_the_task_run(tmp_path, probability):
    record = deliver(
        tmp_path, FakeFactory(), safety_check=safety_check(answer(probability))
    )

    assert record.status == TaskStatus.DONE, record.error
    evidence = record.output["verification"]["safety_check"]
    assert evidence["safe"] is True
    assert evidence["probability"] == probability


@pytest.mark.parametrize(
    "reply",
    [
        answer(0.0027),
        answer(0.89),
        ModelUnavailableError("down"),
        ModelConfigurationError("bad key"),
        ModelError("rejected"),
        RuntimeError("bug"),
        None,
        [],
        {},
        {"safe_to_run": True},
        {"answers": None},
        {"answers": {}},
        {"answers": {"safe_to_run": True}},
        {"answers": {"safe_to_run": {}}},
        answer(None),
        answer(True),
        answer("0.99"),
        answer(1.5),
        answer(-1),
        answer(float("nan")),
    ],
    ids=str,
)
def test_anything_else_blocks_before_any_model_call(tmp_path, reply):
    factory = FakeFactory()
    record = deliver(tmp_path, factory, safety_check=safety_check(reply))

    assert record.status == TaskStatus.BLOCKED
    assert "safety check" in record.error
    assert record.output["safety_check"]["safe"] is False
    assert all(model.requests == [] for model in factory.models.values())


@pytest.mark.parametrize(
    "read",
    [
        lambda: b"<html>",
        lambda: b"\xff",
        lambda: (_ for _ in ()).throw(http.client.IncompleteRead(b"")),
        lambda: (_ for _ in ()).throw(TimeoutError()),
    ],
    ids=["html", "not text", "cut off", "timeout"],
)
def test_a_broken_response_is_a_model_error(monkeypatch, read):
    response = io.BytesIO()
    response.read = read
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: response)
    with pytest.raises(ModelError):
        NvidiaSystemOneClient(api_key="key").evaluate("state", {})


def test_the_required_probability_can_change(tmp_path):
    check = safety_check(answer(0.7), min_probability=0.6)
    assert check.check("Add", "developer").safe
    for invalid in (0, 0.4, 1.1, float("nan")):
        with pytest.raises(ModelConfigurationError):
            safety_check(answer(1), min_probability=invalid)


@pytest.mark.parametrize("value", [None, "", "true", "1", "ON"])
def test_enabled_by_default_and_then_needs_a_key(value):
    env = {} if value is None else {"SAFETY_CHECK_ENABLED": value}
    with pytest.raises(ModelConfigurationError, match="NVIDIA_API_KEY"):
        create_safety_check_from_env(env)
    assert create_safety_check_from_env({**env, "NVIDIA_API_KEY": "key"})


def test_turning_it_off_is_explicit_and_logged(caplog):
    env = {"NVIDIA_API_KEY": "key", "SAFETY_CHECK_ENABLED": "false"}
    assert create_safety_check_from_env(env) is None
    assert "safety check is disabled" in caplog.text


@pytest.mark.parametrize(
    "extra", [{"SAFETY_CHECK_ENABLED": "flase"}, {"SAFETY_MIN_PROBABILITY": "high"}]
)
def test_invalid_settings_are_refused(extra):
    with pytest.raises(ModelConfigurationError, match=next(iter(extra))):
        create_safety_check_from_env({"NVIDIA_API_KEY": "key", **extra})


def test_nothing_starts_when_it_is_enabled_without_a_key(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("SAFETY_CHECK_ENABLED", "true")
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    with pytest.raises(ModelConfigurationError, match="no credentials"):
        create_application(tmp_path / "e.db", tmp_path / "w")

    monkeypatch.setenv("MODEL_PROVIDER", "anthropic")
    monkeypatch.delenv("VERIFICATION_MODEL_NAME", raising=False)
    assert live_run(["--yes"]) == 2
    assert "Not ready: The safety check" in capsys.readouterr().out


def test_the_application_uses_the_check(tmp_path, monkeypatch):
    def down(*args, **kwargs):
        raise OSError("no route")

    monkeypatch.setenv("SAFETY_CHECK_ENABLED", "true")
    monkeypatch.setenv("NVIDIA_API_KEY", "key")
    monkeypatch.setattr(urllib.request, "urlopen", down)
    pipeline = create_application(
        tmp_path / "e.db", tmp_path / "w", agents=FakeFactory().agents()
    )
    pipeline.submit(TaskRequest("Add numbers", "developer"))
    (record,) = pipeline.run_until_idle()

    assert record.status == TaskStatus.BLOCKED
    assert "no route" in record.error
    assert pipeline.dead_letter_queue.size() == 1
