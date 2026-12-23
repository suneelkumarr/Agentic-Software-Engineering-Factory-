import logging
import os
from typing import Mapping

from app.models.base import LanguageModel
from app.models.claude import DEFAULT_CLAUDE_MODEL, ClaudeModel
from app.models.errors import ModelConfigurationError
from app.models.nvidia_systemone import (
    DEFAULT_SYSTEMONE_MODEL,
    DEFAULT_SYSTEMONE_URL,
    NvidiaSystemOneClient,
)
from app.models.openai_compatible import (
    DEFAULT_FALLBACK_BASE_URL,
    DEFAULT_FALLBACK_MODEL,
    DEFAULT_NVIDIA_BASE_URL,
    DEFAULT_NVIDIA_MODEL,
    DEFAULT_OPENAI_COMPATIBLE_BASE_URL,
    DEFAULT_OPENAI_COMPATIBLE_MODEL,
    FallbackEndpoint,
    OpenAICompatibleModel,
)

logger = logging.getLogger(__name__)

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
        extra_fallbacks: list[FallbackEndpoint] = []
        for prefix in ("FALLBACK_1", "FALLBACK_2"):
            fb_key = env.get(f"{prefix}_API_KEY", "").strip()
            fb_base = env.get(f"{prefix}_BASE_URL", "").strip()
            fb_model = env.get(f"{prefix}_MODEL", "").strip()
            if fb_key and fb_base:
                extra_fallbacks.append(
                    FallbackEndpoint(
                        base_url=fb_base,
                        api_key=fb_key,
                        model=fb_model or DEFAULT_OPENAI_COMPATIBLE_MODEL,
                        input_usd_per_million=env.get(
                            f"{prefix}_INPUT_USD_PER_M", ""
                        ).strip()
                        or None,
                        output_usd_per_million=env.get(
                            f"{prefix}_OUTPUT_USD_PER_M", ""
                        ).strip()
                        or None,
                    )
                )

        if not extra_fallbacks:
            nvidia_key = env.get("NVIDIA_API_KEY", "").strip()
            if nvidia_key:
                extra_fallbacks.append(
                    FallbackEndpoint(
                        base_url=env.get("NVIDIA_BASE_URL", "").strip()
                        or DEFAULT_NVIDIA_BASE_URL,
                        api_key=nvidia_key,
                        model=env.get("NVIDIA_MODEL", "").strip()
                        or DEFAULT_NVIDIA_MODEL,
                    )
                )
            return OpenAICompatibleModel(
                model=env.get("MODEL_NAME", "").strip()
                or DEFAULT_OPENAI_COMPATIBLE_MODEL,
                base_url=env.get("OPENAI_BASE_URL", "").strip()
                or DEFAULT_OPENAI_COMPATIBLE_BASE_URL,
                api_key=env.get("OPENAI_API_KEY", "").strip() or None,
                fallback_base_url=env.get("FREEMODEL_BASE_URL", "").strip()
                or DEFAULT_FALLBACK_BASE_URL,
                fallback_api_key=env.get("FREEMODEL_API_KEY", "").strip() or None,
                fallback_model=env.get("FREEMODEL_MODEL", "").strip()
                or DEFAULT_FALLBACK_MODEL,
                fallbacks=tuple(extra_fallbacks),
            )

        return OpenAICompatibleModel(
            model=env.get("MODEL_NAME", "").strip()
            or DEFAULT_OPENAI_COMPATIBLE_MODEL,
            base_url=env.get("OPENAI_BASE_URL", "").strip()
            or DEFAULT_OPENAI_COMPATIBLE_BASE_URL,
            api_key=env.get("OPENAI_API_KEY", "").strip() or None,
            fallback_api_key="",
            fallbacks=tuple(extra_fallbacks),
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
            logger.warning(
                "VERIFICATION_MODEL_NAME is unset; verification shares writer model '%s'",
                name,
            )
        else:
            writer = _writer_name(env)
            name = next(m for m in CHECKING_CLAUDE_MODELS if m != writer)
    return create_model_from_env({**env, "MODEL_NAME": name})


def create_safety_evaluator_from_env(
    env: Mapping[str, str] | None = None,
) -> NvidiaSystemOneClient | None:
    """Build NvidiaSystemOneClient when NVIDIA_API_KEY is configured."""
    env = os.environ if env is None else env
    enabled = env.get("ENABLE_NVIDIA_SYSTEMONE", "true").strip().lower()
    if enabled in {"0", "false", "no", "off"}:
        return None

    api_key = env.get("NVIDIA_API_KEY", "").strip()
    if not api_key:
        return None

    return NvidiaSystemOneClient(
        api_key=api_key,
        model=env.get("NVIDIA_SYSTEMONE_MODEL", "").strip()
        or DEFAULT_SYSTEMONE_MODEL,
        endpoint=env.get("NVIDIA_SYSTEMONE_URL", "").strip()
        or DEFAULT_SYSTEMONE_URL,
    )


def _writer_name(env: Mapping[str, str]) -> str:
    return env.get("MODEL_NAME", "").strip() or DEFAULT_CLAUDE_MODEL
