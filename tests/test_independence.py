"""The model that checks code must not be the one that wrote it."""

import pytest

from app.main import create_application
from app.models import (
    ClaudeModel,
    Independence,
    ModelConfigurationError,
    OpenAICompatibleModel,
    create_verification_model_from_env,
)

MODEL, FAMILY = Independence.MODEL, Independence.FAMILY
CLAUDE = {"MODEL_PROVIDER": "anthropic"}
GATEWAY = {"MODEL_PROVIDER": "openai_compatible", "OPENAI_API_KEY": "key"}


@pytest.mark.parametrize(
    "level, writer, checker, independent",
    [
        (MODEL, "claude-opus-5-6", "claude-opus-5-5", True),
        (MODEL, "claude-opus-5-6", "Anthropic/Claude-Opus-5-6", False),
        (MODEL, "claude-haiku-4-5", "claude-haiku-4-5-20251001", False),
        (MODEL, "deepseek-r1", "deepseek/deepseek-r1:free", False),
        (FAMILY, "claude-opus-5-6", "claude-opus-5-5", False),
        (FAMILY, "claude-opus-5-6", "openai/gpt-5", True),
        (FAMILY, "o3", "gpt-5", False),
        (FAMILY, "llama-3.3-70b", "deepseek-r1-distill-llama-70b", False),
        (FAMILY, "claude-opus-5-6", "mystery-1", False),
        (FAMILY, "auto", "claude-opus-5-6", False),
    ],
)
def test_what_counts_as_independent(level, writer, checker, independent):
    assert (level.problem([writer], [checker]) is None) is independent


def test_unknown_models_are_not_independent():
    assert MODEL.problem([], ["a"]) and MODEL.problem(["a"], [])
    assert MODEL.problem(["a"], ["b", "a"])
    assert MODEL.problem(["auto"], ["b"], answered=True)


@pytest.mark.parametrize(
    "env, problem",
    [
        ({**CLAUDE, "VERIFICATION_MODEL_NAME": "claude-opus-5-6"}, "its own work"),
        ({**CLAUDE, "MODEL_INDEPENDENCE": "family"}, "share the model family"),
        ({**CLAUDE, "MODEL_INDEPENDENCE": "famly"}, "must be model or family"),
        (GATEWAY, "Set VERIFICATION_MODEL_NAME"),
        ({**GATEWAY, "VERIFICATION_MODEL_NAME": "auto"}, "its own work"),
        ({**CLAUDE, "VERIFICATION_MODEL_PROVIDER": "x"}, "Unknown VERIFICATION"),
    ],
)
def test_a_setup_without_independence_is_refused(env, problem):
    with pytest.raises(ModelConfigurationError, match=problem):
        create_verification_model_from_env(env)


def test_another_provider_can_check():
    checker = create_verification_model_from_env(
        {
            **GATEWAY,
            **CLAUDE,
            "MODEL_INDEPENDENCE": "family",
            "VERIFICATION_MODEL_PROVIDER": "openai_compatible",
            "VERIFICATION_MODEL_NAME": "gpt-5",
        }
    )
    assert isinstance(checker, OpenAICompatibleModel)
    assert checker._model == "gpt-5"

    checker = create_verification_model_from_env(
        {**GATEWAY, "VERIFICATION_MODEL_PROVIDER": "anthropic"}
    )
    assert isinstance(checker, ClaudeModel)


def test_the_application_does_not_start_without_independence(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("MODEL_INDEPENDENCE", "family")
    monkeypatch.delenv("VERIFICATION_MODEL_PROVIDER", raising=False)
    with pytest.raises(ModelConfigurationError, match="family"):
        create_application(tmp_path / "e.db", tmp_path / "w")
