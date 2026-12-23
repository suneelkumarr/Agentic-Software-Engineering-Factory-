import pytest

from app.models import (
    ModelConfigurationError,
    ModelMessage,
    ModelOutputError,
    ModelOutputTruncatedError,
    ModelRefusedError,
    ModelRequest,
    OpenAICompatibleModel,
    create_model_from_env,
)


def test_openai_compatible_model_requires_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(ModelConfigurationError):
        OpenAICompatibleModel()


def test_openai_compatible_model_generates_response():
    captured = {}

    def fake_transport(url, headers, payload, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["payload"] = payload
        return {
            "model": "auto-resolved",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": '{"summary":"ok","files":[]}'},
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8},
        }

    model = OpenAICompatibleModel(
        model="auto",
        base_url="https://api.hcnsec.cn/v1",
        api_key="test-key",
        transport=fake_transport,
    )

    resp = model.generate(
        ModelRequest(
            system="You are helpful.",
            messages=(ModelMessage("user", "Say hello."),),
            response_schema={"type": "object"},
        )
    )

    assert captured["url"] == "https://api.hcnsec.cn/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["payload"]["model"] == "auto"
    assert captured["payload"]["response_format"]["type"] == "json_schema"
    assert resp.text == '{"summary":"ok","files":[]}'
    assert resp.model == "auto-resolved"
    assert resp.usage == {"input_tokens": 12, "output_tokens": 8}


def test_openai_compatible_model_maps_finish_reasons():
    def make_model(finish_reason: str, content: str = "hi"):
        return OpenAICompatibleModel(
            api_key="test-key",
            transport=lambda *_: {
                "choices": [
                    {
                        "finish_reason": finish_reason,
                        "message": {"content": content},
                    }
                ]
            },
        )

    with pytest.raises(ModelRefusedError):
        make_model("content_filter").generate(
            ModelRequest(system="", messages=(ModelMessage("user", "hi"),))
        )

    with pytest.raises(ModelOutputTruncatedError):
        make_model("length").generate(
            ModelRequest(system="", messages=(ModelMessage("user", "hi"),))
        )

    with pytest.raises(ModelOutputError):
        make_model("stop", content="").generate(
            ModelRequest(system="", messages=(ModelMessage("user", "hi"),))
        )


def test_factory_builds_openai_compatible_from_env():
    model = create_model_from_env(
        env={
            "MODEL_PROVIDER": "openai_compatible",
            "MODEL_NAME": "auto",
            "OPENAI_BASE_URL": "https://api.hcnsec.cn/v1",
            "OPENAI_API_KEY": "test-key",
        }
    )
    assert isinstance(model, OpenAICompatibleModel)
