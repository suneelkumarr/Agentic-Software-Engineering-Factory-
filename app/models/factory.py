import logging
import os
from typing import Mapping

from app.models.base import LanguageModel
from app.models.claude import DEFAULT_CLAUDE_MODEL, ClaudeModel
from app.models.errors import ModelConfigurationError
from app.models.independence import INDEPENDENCE_VARIABLE, Independence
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
from app.models.safety import (
    DEFAULT_MIN_PROBABILITY,
    SAFETY_PROBABILITY_VARIABLE,
    SafetyCheck,
)

logger = logging.getLogger(__name__)

# The first one that did not write the code checks it. Both are of the same
# class, so that checking is not the weaker half.
CHECKING_CLAUDE_MODELS = ("claude-opus-5-5", DEFAULT_CLAUDE_MODEL)

SAFETY_VARIABLE = "SAFETY_CHECK_ENABLED"
_OPENAI_PROVIDERS = frozenset({"openai", "openai_compatible", "hcnsec"})


def create_model_from_env(
    env: Mapping[str, str] | None = None,
) -> LanguageModel | None:
    """Build the model chosen by MODEL_PROVIDER, or None when it is unset.

    To add a provider, implement LanguageModel and add a branch here.
    """
    env = os.environ if env is None else env
    provider = _provider(env, "MODEL_PROVIDER")

    if not provider:
        return None
    if provider == "anthropic":
        return ClaudeModel(
            model=env.get("MODEL_NAME", "").strip() or DEFAULT_CLAUDE_MODEL
        )
    if provider in _OPENAI_PROVIDERS:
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
    raise AssertionError(f"No branch for the provider {provider}")


def create_verification_model_from_env(
    env: Mapping[str, str] | None = None,
) -> LanguageModel | None:
    """Build the model for the agents that check the developer agent's work.

    VERIFICATION_MODEL_PROVIDER and VERIFICATION_MODEL_NAME choose it. A model
    that is not independent of the writer, as MODEL_INDEPENDENCE defines it, is
    refused, because a model tends to miss its own mistakes.
    """
    env = dict(os.environ if env is None else env)
    writer_provider = _provider(env, "MODEL_PROVIDER")
    if not writer_provider:
        return None
    provider = _provider(env, "VERIFICATION_MODEL_PROVIDER") or writer_provider
    writer = env.get("MODEL_NAME", "").strip() or _default_name(writer_provider)
    name = env.get("VERIFICATION_MODEL_NAME", "").strip()
    if not name:
        if provider != "anthropic":
            raise ModelConfigurationError(
                "Set VERIFICATION_MODEL_NAME to a model that did not write the "
                f"code; {writer} writes it"
            )
        name = next(m for m in CHECKING_CLAUDE_MODELS if m != writer)

    independence = Independence.from_env(env)
    problem = independence.problem([writer], [name])
    if problem:
        raise ModelConfigurationError(
            f"{problem}. {INDEPENDENCE_VARIABLE}={independence.value} needs "
            f"another {independence.value} for checking; set "
            "VERIFICATION_MODEL_NAME and, for another provider, "
            "VERIFICATION_MODEL_PROVIDER"
        )
    return create_model_from_env(
        {**env, "MODEL_PROVIDER": provider, "MODEL_NAME": name}
    )


def create_safety_check_from_env(
    env: Mapping[str, str] | None = None,
) -> SafetyCheck | None:
    """Build the safety check, or None when SAFETY_CHECK_ENABLED turns it off.

    It is on by default, and then a missing key is an error.
    """
    env = os.environ if env is None else env
    enabled = env.get(SAFETY_VARIABLE, "").strip().lower() or "true"
    if enabled in {"0", "false", "no", "off"}:
        logger.warning(
            "The safety check is disabled (%s=%s); tasks run without a safety "
            "verdict",
            SAFETY_VARIABLE,
            enabled,
        )
        return None
    if enabled not in {"1", "true", "yes", "on"}:
        raise ModelConfigurationError(
            f"{SAFETY_VARIABLE} must be true or false, not {enabled!r}"
        )

    api_key = env.get("NVIDIA_API_KEY", "").strip()
    if not api_key:
        raise ModelConfigurationError(
            "The safety check is enabled but has no credentials; set "
            f"NVIDIA_API_KEY, or {SAFETY_VARIABLE}=false to run without it"
        )
    minimum = env.get(SAFETY_PROBABILITY_VARIABLE, "").strip()
    try:
        min_probability = float(minimum) if minimum else DEFAULT_MIN_PROBABILITY
    except ValueError:
        raise ModelConfigurationError(
            f"{SAFETY_PROBABILITY_VARIABLE} must be a number, not {minimum!r}"
        ) from None
    return SafetyCheck(
        NvidiaSystemOneClient(
            api_key=api_key,
            model=env.get("NVIDIA_SYSTEMONE_MODEL", "").strip()
            or DEFAULT_SYSTEMONE_MODEL,
            endpoint=env.get("NVIDIA_SYSTEMONE_URL", "").strip()
            or DEFAULT_SYSTEMONE_URL,
        ),
        min_probability,
    )


def _provider(env: Mapping[str, str], variable: str) -> str:
    provider = env.get(variable, "").strip().lower()
    if provider and provider != "anthropic" and provider not in _OPENAI_PROVIDERS:
        raise ModelConfigurationError(f"Unknown {variable}: {provider}")
    return provider


def _default_name(provider: str) -> str:
    if provider == "anthropic":
        return DEFAULT_CLAUDE_MODEL
    return DEFAULT_OPENAI_COMPATIBLE_MODEL
