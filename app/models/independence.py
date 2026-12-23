"""Decides whether one model may check the work of another."""

import os
import re
from enum import Enum
from typing import Iterable, Mapping

from app.models.errors import ModelConfigurationError

INDEPENDENCE_VARIABLE = "MODEL_INDEPENDENCE"

# A router picks the model behind this name, so the name identifies none.
_ROUTED = "auto"

# Who trained a model, recognized by its name. A name can match several, such
# as a Llama model that was tuned to imitate DeepSeek.
_FAMILIES = {
    "anthropic": r"claude",
    "openai": r"gpt|codex|\bo[1-9]\b",
    "google": r"gemini|gemma",
    "meta": r"llama",
    "deepseek": r"deepseek",
    "alibaba": r"qwen|qwq",
    "mistral": r"mi[sx]tral|codestral|devstral|magistral",
    "nvidia": r"nemotron",
    "xai": r"grok",
    "moonshot": r"kimi",
    "zhipu": r"\bglm",
    "minimax": r"minimax",
    "cohere": r"\bcommand-",
    "microsoft": r"\bphi-?\d",
}


class Independence(Enum):
    """How much the models that check code must differ from its writer."""

    MODEL = "model"
    FAMILY = "family"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Independence":
        env = os.environ if env is None else env
        value = env.get(INDEPENDENCE_VARIABLE, "").strip().lower()
        try:
            return cls(value) if value else cls.MODEL
        except ValueError:
            # A typo must not quietly weaken the rule.
            raise ModelConfigurationError(
                f"{INDEPENDENCE_VARIABLE} must be model or family, not {value!r}"
            ) from None

    def problem(
        self,
        writers: Iterable[str],
        checkers: Iterable[str],
        answered: bool = False,
    ) -> str | None:
        """Say why the checkers are not independent, or None when they are.

        What cannot be shown to differ counts as a problem. With answered, the
        names are those of models that replied, so a router's name is no answer.
        """
        writers, checkers = set(writers), set(checkers)
        names = writers | checkers
        if not writers or not checkers:
            return "It is not known which model wrote or checked the code"
        if answered and _ROUTED in map(model_id, names):
            return "The provider did not say which model answered"

        same = set(map(model_id, writers)) & set(map(model_id, checkers))
        if same:
            return f"The model {_list(same)} would check its own work"
        if self is Independence.MODEL:
            return None

        unknown = {name for name in names if not model_families(name)}
        if unknown:
            return f"The model family of {_list(unknown)} is not known"
        shared = _families(writers) & _families(checkers)
        if shared:
            return (
                f"{_list(writers)} and {_list(checkers)} share the model family "
                f"{_list(shared)}"
            )
        return None


def model_id(name: str) -> str:
    """Drop what does not change the model: vendor prefix, variant and date."""
    name = name.strip().lower().rsplit("/", 1)[-1].split(":", 1)[0]
    return re.sub(r"[-@](\d{8}|\d{4}-\d{2}-\d{2})$", "", name)


def model_families(name: str) -> frozenset[str]:
    name = name.lower()
    return frozenset(
        family for family, pattern in _FAMILIES.items() if re.search(pattern, name)
    )


def _families(names: Iterable[str]) -> set[str]:
    return {family for name in names for family in model_families(name)}


def _list(names: Iterable[str]) -> str:
    return ", ".join(sorted(names))
