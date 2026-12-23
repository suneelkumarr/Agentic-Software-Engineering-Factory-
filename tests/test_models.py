"""The Claude adapter runs against the real SDK with a fake HTTP transport."""

import json

import anthropic
import httpx2
import pytest

from app.models import (
    ClaudeModel,
    ModelConfigurationError,
    ModelError,
    ModelMessage,
    ModelOutputError,
    ModelOutputTruncatedError,
    ModelRefusedError,
    ModelRequest,
    ModelUnavailableError,
    create_model_from_env,
    create_verification_model_from_env,
)

REQUEST = ModelRequest(
    system="Be brief",
    messages=(ModelMessage("user", "Hello"),),
    response_schema={"type": "object"},
)


def stream_body(text="{}", stop_reason="end_turn"):
    events = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-6",
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {
                    "input_tokens": 5,
                    "cache_read_input_tokens": 10,
                    "output_tokens": 1,
                },
            },
        },
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": text},
        },
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 7},
        },
        {"type": "message_stop"},
    ]
    return "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
        for event in events
    )


def claude(handler):
    return ClaudeModel(
        client=anthropic.Anthropic(
            api_key="test",
            base_url="http://claude.test",
            max_retries=0,
            http_client=anthropic.DefaultHttpxClient(
                transport=httpx2.MockTransport(handler)
            ),
        )
    )


def answer(**kwargs):
    return lambda request: httpx2.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text=stream_body(**kwargs),
    )


def test_claude_sends_the_request_and_reads_the_answer():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return answer(text='{"ok": true}')(request)

    response = claude(handler).generate(REQUEST)

    assert response.text == '{"ok": true}'
    assert response.model == "claude-opus-5-6"
    assert response.usage == {"input_tokens": 15, "output_tokens": 7}
    body = sent[0]
    assert body["model"] == "claude-opus-5-6"
    assert body["system"] == "Be brief"
    assert body["messages"] == [{"role": "user", "content": "Hello"}]
    assert body["output_config"]["format"] == {
        "type": "json_schema",
        "schema": {"type": "object"},
    }


@pytest.mark.parametrize(
    "stop_reason, error",
    [
        ("refusal", ModelRefusedError),
        ("max_tokens", ModelOutputTruncatedError),
        ("model_context_window_exceeded", ModelOutputTruncatedError),
        ("schema_enforcement_failed", ModelOutputError),
    ],
)
def test_claude_rejects_incomplete_answers(stop_reason, error):
    with pytest.raises(ModelError) as caught:
        claude(answer(stop_reason=stop_reason)).generate(REQUEST)
    assert type(caught.value) is error


def test_claude_reports_an_interrupted_answer_as_unavailable():
    body = stream_body().split("event: message_delta")[0]

    def handler(request):
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=body
        )

    with pytest.raises(ModelUnavailableError, match="interrupted"):
        claude(handler).generate(REQUEST)


@pytest.mark.parametrize(
    "status, error",
    [
        (400, ModelError),
        (401, ModelConfigurationError),
        (404, ModelConfigurationError),
        (429, ModelUnavailableError),
        (529, ModelUnavailableError),
    ],
)
def test_claude_translates_http_errors(status, error):
    def handler(request):
        return httpx2.Response(
            status,
            json={"type": "error", "error": {"type": "x", "message": "no"}},
        )

    with pytest.raises(ModelError) as caught:
        claude(handler).generate(REQUEST)
    assert type(caught.value) is error


@pytest.mark.parametrize(
    "error_type, error",
    [
        ("overloaded_error", ModelUnavailableError),
        ("rate_limit_error", ModelUnavailableError),
        ("invalid_request_error", ModelError),
    ],
)
def test_claude_translates_errors_in_the_middle_of_an_answer(error_type, error):
    event = {"type": "error", "error": {"type": error_type, "message": "no"}}
    body = (
        stream_body().split("event: content_block_stop")[0]
        + f"event: error\ndata: {json.dumps(event)}\n\n"
    )

    def handler(request):
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=body
        )

    with pytest.raises(ModelError) as caught:
        claude(handler).generate(REQUEST)
    assert type(caught.value) is error


def test_claude_translates_connection_errors():
    def handler(request):
        raise httpx2.ConnectError("offline")

    with pytest.raises(ModelUnavailableError):
        claude(handler).generate(REQUEST)


def test_claude_without_credentials(monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    model = create_model_from_env({"MODEL_PROVIDER": "anthropic"})
    with pytest.raises(ModelConfigurationError, match="ANTHROPIC_API_KEY"):
        model.generate(REQUEST)


def test_provider_selection():
    assert create_model_from_env({}) is None
    assert isinstance(
        create_model_from_env({"MODEL_PROVIDER": "Anthropic"}), ClaudeModel
    )
    with pytest.raises(ModelConfigurationError, match="Unknown"):
        create_model_from_env({"MODEL_PROVIDER": "other"})


def test_checking_agents_can_use_another_model():
    env = {"MODEL_PROVIDER": "anthropic", "MODEL_NAME": "writer"}
    env["VERIFICATION_MODEL_NAME"] = "checker"

    assert create_verification_model_from_env(env)._model == "checker"
    assert create_model_from_env(env)._model == "writer"
    assert create_verification_model_from_env({}) is None


@pytest.mark.parametrize("name", ["", "claude-opus-5-6", "claude-opus-5-5"])
def test_checking_agents_use_another_model_by_default(name):
    env = {"MODEL_PROVIDER": "anthropic", "MODEL_NAME": name}

    writer = create_model_from_env(env)._model
    assert create_verification_model_from_env(env)._model != writer
