import os
from typing import Mapping

from app.models.base import LanguageModel
from app.models.claude import DEFAULT_CLAUDE_MODEL, ClaudeModel
from app.models.errors import ModelConfigurationError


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
        return ClaudeModel(
            model=env.get("MODEL_NAME", "").strip() or DEFAULT_CLAUDE_MODEL
        )
    raise ModelConfigurationError(f"Unknown MODEL_PROVIDER: {provider}")
