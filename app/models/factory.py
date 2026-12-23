import os
from typing import Mapping

from app.models.base import LanguageModel
from app.models.claude import DEFAULT_CLAUDE_MODEL, ClaudeModel
from app.models.errors import ModelConfigurationError
from app.models.openai_compatible import (
    DEFAULT_OPENAI_COMPATIBLE_BASE_URL,
    DEFAULT_OPENAI_COMPATIBLE_MODEL,
    OpenAICompatibleModel,
)

# The first one that did not write the code checks it. Both are of the same
# class, so that checking is not the weaker half.
CHECKING_CLAUDE_MODELS = ("claude-opus-5-5", DEFAULT_CLAUDE_MODEL)


def create_model_from_env(
    env: Mapping[str, str] | None = None,
) -> LanguageModel | None:
    """Build the model chosen by MODEL_PROVIDER, or None when it is unset.

    To add a provider, implement LanguageModel and add a branch here.
    """
    env = os.environ if env is None else env
    provider = env.get("MODEL_PROVIDER", "").strip().lower()

    if not provider:
        return None
    if provider == "anthropic":
        return ClaudeModel(model=_writer_name(env))
    if provider in {"openai", "openai_compatible", "hcnsec"}:
        return OpenAICompatibleModel(
            model=env.get("MODEL_NAME", "").strip()
            or DEFAULT_OPENAI_COMPATIBLE_MODEL,
            base_url=env.get("OPENAI_BASE_URL", "").strip()
            or DEFAULT_OPENAI_COMPATIBLE_BASE_URL,
            api_key=env.get("OPENAI_API_KEY", "").strip() or None,
        )
    raise ModelConfigurationError(f"Unknown MODEL_PROVIDER: {provider}")


def create_verification_model_from_env(
    env: Mapping[str, str] | None = None,
) -> LanguageModel | None:
    """Build the model for the agents that check the developer agent's work.

    VERIFICATION_MODEL_NAME chooses it. By default it differs from the model
    that writes the code, because a model tends to miss its own mistakes.
    """
    env = dict(os.environ if env is None else env)
    provider = env.get("MODEL_PROVIDER", "").strip().lower()
    name = env.get("VERIFICATION_MODEL_NAME", "").strip()
    if not name:
        if provider in {"openai", "openai_compatible", "hcnsec"}:
            name = env.get("MODEL_NAME", "").strip() or DEFAULT_OPENAI_COMPATIBLE_MODEL
        else:
            writer = _writer_name(env)
            name = next(m for m in CHECKING_CLAUDE_MODELS if m != writer)
    return create_model_from_env({**env, "MODEL_NAME": name})


def _writer_name(env: Mapping[str, str]) -> str:
    return env.get("MODEL_NAME", "").strip() or DEFAULT_CLAUDE_MODEL
