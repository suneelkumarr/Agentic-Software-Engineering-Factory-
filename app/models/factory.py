import os
from typing import Mapping

from app.models.base import LanguageModel
from app.models.claude import DEFAULT_CLAUDE_MODEL, ClaudeModel
from app.models.errors import ModelConfigurationError


def create_model_from_env(
    env: Mapping[str, str] | None = None,
    name_variables: tuple[str, ...] = ("MODEL_NAME",),
) -> LanguageModel | None:
    """Build the model chosen by MODEL_PROVIDER, or None when it is unset.

    Its name comes from the first of name_variables that is set.

    To add a provider, implement LanguageModel and add a branch here.
    """
    env = os.environ if env is None else env
    provider = env.get("MODEL_PROVIDER", "").strip().lower()

    if not provider:
        return None
    if provider == "anthropic":
        names = (env.get(variable, "").strip() for variable in name_variables)
        return ClaudeModel(model=next(filter(None, names), DEFAULT_CLAUDE_MODEL))
    raise ModelConfigurationError(f"Unknown MODEL_PROVIDER: {provider}")
