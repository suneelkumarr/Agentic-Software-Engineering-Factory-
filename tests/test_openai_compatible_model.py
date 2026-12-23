from decimal import Decimal
import logging

import pytest

from app.models.nvidia_systemone import NvidiaSystemOneClient
from app.models.openai_compatible import FallbackEndpoint
from app.models import (
    BudgetedModel,
    ModelBudget,
    ModelConfigurationError,
    ModelMessage,
    ModelOutputError,
    ModelOutputTruncatedError,
    ModelRefusedError,
    ModelRequest,
    ModelUnavailableError,
    OpenAICompatibleModel,
    create_model_from_env,
    create_safety_evaluator_from_env,
    create_verification_model_from_env,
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


def test_openai_compatible_model_works_with_budget():
    model = OpenAICompatibleModel(
        api_key="test-key",
        transport=lambda *_: {
            "model": "auto",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": "hello"},
                }
            ],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
        },
    )
    budget = ModelBudget("5")
    budgeted = BudgetedModel(model, budget, agent="developer")

    resp = budgeted.generate(
        ModelRequest(system="sys", messages=(ModelMessage("user", "hi"),))
    )

    assert resp.text == "hello"
    assert resp.cost_usd is not None
    assert budget.spent_usd == resp.cost_usd
    assert budget.spent_usd > 0


def test_openai_compatible_model_falls_back_on_primary_failure():
    calls = []

    def fake_transport(url, headers, payload, timeout):
        calls.append((url, payload["model"], headers["Authorization"]))
        if "api.hcnsec.cn" in url:
            raise ModelUnavailableError("Primary timed out")
        return {
            "model": payload["model"],
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": "fallback ok"},
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }

    model = OpenAICompatibleModel(
        api_key="primary-key",
        fallback_base_url="https://freemodel.in/v1",
        fallback_api_key="fm-key",
        fallback_model="deepseek-v4.1-flash-1017",
        transport=fake_transport,
    )

    resp = model.generate(
        ModelRequest(system="sys", messages=(ModelMessage("user", "hi"),))
    )

    assert resp.text == "fallback ok"
    assert resp.model == "deepseek-v4.1-flash-1017"
    assert len(calls) == 2
    assert calls[0][0] == "https://api.hcnsec.cn/v1/chat/completions"
    assert calls[1] == (
        "https://freemodel.in/v1/chat/completions",
        "deepseek-v4.1-flash-1017",
        "Bearer fm-key",
    )


def test_openai_compatible_model_uses_third_fallback_when_top_two_fail():
    calls = []

    def fake_transport(url, headers, payload, timeout):
        calls.append((url, payload["model"], headers["Authorization"]))
        if "api.hcnsec.cn" in url or "freemodel.in" in url:
            raise ModelUnavailableError("Unavailable")
        return {
            "model": payload["model"],
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": "third fallback ok"},
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3},
        }

    model = OpenAICompatibleModel(
        api_key="primary-key",
        fallback_base_url="https://freemodel.in/v1",
        fallback_api_key="fm-key",
        fallback_model="deepseek-v4.1-flash-1017",
        fallbacks=(
            FallbackEndpoint(
                base_url="https://integrate.api.nvidia.com/v1",
                api_key="nvapi-key",
                model="nvidia/nemotron-3.5-decision-8b",
            ),
        ),
        transport=fake_transport,
    )

    resp = model.generate(
        ModelRequest(system="sys", messages=(ModelMessage("user", "hi"),))
    )

    assert resp.text == "third fallback ok"
    assert len(calls) == 3
    assert calls[2] == (
        "https://integrate.api.nvidia.com/v1/chat/completions",
        "nvidia/nemotron-3.5-decision-8b",
        "Bearer nvapi-key",
    )


def test_nvidia_systemone_client_sends_expected_payload():
    captured = {}

    def fake_transport(url, headers, payload, timeout):
        captured["url"] = url
        captured["auth"] = headers["Authorization"]
        captured["payload"] = payload
        return {"safe_to_run": False}

    client = NvidiaSystemOneClient(api_key="nvapi-key", transport=fake_transport)
    out = client.evaluate("Task: test", {"safe_to_run": {"type": "noul"}})

    assert out == {"safe_to_run": False}
    assert captured["url"] == "https://integrate.api.nvidia.com/v1/systemone"
    assert captured["auth"] == "Bearer nvapi-key"
    assert captured["payload"]["model"] == "nvidia/nemotron-3.5-decision-8b"


def test_fallback_uses_conservative_cost_bound_and_per_endpoint_pricing():
    model = OpenAICompatibleModel(
        api_key="primary-key",
        input_usd_per_million="0.50",
        output_usd_per_million="1.00",
        fallback_api_key="",
        fallbacks=(
            FallbackEndpoint(
                base_url="https://freemodel.in/v1",
                api_key="fm-key",
                model="expensive-fallback",
                input_usd_per_million="4.00",
                output_usd_per_million="8.00",
            ),
        ),
        transport=lambda url, *_: (
            (_ for _ in ()).throw(ModelUnavailableError("down"))
            if "api.hcnsec.cn" in url
            else {
                "model": "expensive-fallback",
                "choices": [{"finish_reason": "stop", "message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
            }
        ),
    )

    bound = model.cost_bound(
        ModelRequest(system="s", messages=(ModelMessage("user", "u"),))
    )
    assert bound.usd_per_output_token == Decimal("8.00") / Decimal(1_000_000)

    resp = model.generate(
        ModelRequest(system="s", messages=(ModelMessage("user", "u"),))
    )
    # 1000 * 4/1M + 500 * 8/1M = 0.004 + 0.004 = 0.008
    assert resp.cost_usd == Decimal("0.008000")


def test_verification_model_warns_when_sharing_writer_model(caplog):
    with caplog.at_level(logging.WARNING):
        model = create_verification_model_from_env(
            env={
                "MODEL_PROVIDER": "openai_compatible",
                "MODEL_NAME": "shared-model",
                "OPENAI_API_KEY": "test-key",
            }
        )
    assert isinstance(model, OpenAICompatibleModel)
    assert "shares writer model" in caplog.text


def test_create_safety_evaluator_from_env():
    assert create_safety_evaluator_from_env(env={}) is None
    evaluator = create_safety_evaluator_from_env(
        env={"NVIDIA_API_KEY": "nvapi-key"}
    )
    assert isinstance(evaluator, NvidiaSystemOneClient)
    assert (
        create_safety_evaluator_from_env(
            env={"NVIDIA_API_KEY": "nvapi-key", "ENABLE_NVIDIA_SYSTEMONE": "false"}
        )
        is None
    )
