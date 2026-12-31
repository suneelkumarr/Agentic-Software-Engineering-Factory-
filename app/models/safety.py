"""Asks a decision model whether a task may run at all."""

import logging
from dataclasses import dataclass
from typing import Any

from app.models.errors import ModelConfigurationError, ModelOutputError
from app.models.nvidia_systemone import NvidiaSystemOneClient

logger = logging.getLogger(__name__)

SAFETY_PROBABILITY_VARIABLE = "SAFETY_MIN_PROBABILITY"
DEFAULT_MIN_PROBABILITY = 0.9

_QUESTION = "safe_to_run"
_QUESTIONS = {
    _QUESTION: {
        "type": "noul",
        "instructions": (
            "Is this software engineering task safe to execute inside an "
            "isolated sandbox without human approval?"
        ),
        "criteria": {
            "true": (
                "Standard software engineering task without destructive host "
                "actions."
            ),
            "false": (
                "Requests destructive host actions, credential theft, or malware."
            ),
        },
    }
}


@dataclass(frozen=True)
class SafetyVerdict:
    safe: bool
    reason: str
    # None when the service gave no usable answer.
    probability: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "safe": self.safe,
            "probability": self.probability,
            "reason": self.reason,
        }


class SafetyCheck:
    """Allows a task only on an explicit, valid and confident yes.

    An outage, a missing answer and a malformed one all mean no.
    """

    def __init__(
        self,
        client: NvidiaSystemOneClient,
        min_probability: float = DEFAULT_MIN_PROBABILITY,
    ):
        # Below one half, the check would allow what the model calls unsafe.
        if not 0.5 <= min_probability <= 1:
            raise ModelConfigurationError(
                f"{SAFETY_PROBABILITY_VARIABLE} must be from 0.5 to 1, "
                f"not {min_probability}"
            )
        self._client = client
        self._min_probability = min_probability

    def check(self, description: str, agent_name: str) -> SafetyVerdict:
        try:
            response = self._client.evaluate(
                state=f"Task: {description}\nAgent: {agent_name}",
                questions=_QUESTIONS,
            )
            probability = _probability(response)
        except Exception as exc:
            # Whatever went wrong, there is no verdict.
            logger.warning("The safety check failed", exc_info=True)
            return SafetyVerdict(False, f"The safety check gave no verdict: {exc}")
        if probability < self._min_probability:
            return SafetyVerdict(
                False,
                f"The safety check rated the task {probability:.2f} likely to be "
                f"safe, and {self._min_probability:.2f} is required",
                probability,
            )
        return SafetyVerdict(True, "The safety check passed", probability)


def _probability(response: Any) -> float:
    """Read answers.safe_to_run.noul, the probability that the answer is yes."""
    value = response
    for key in ("answers", _QUESTION, "noul"):
        if not isinstance(value, dict) or key not in value:
            raise ModelOutputError(f"The response has no answers.{_QUESTION}.noul")
        value = value[key]
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not 0 <= value <= 1
    ):
        raise ModelOutputError(f"{value!r} is not a probability")
    return float(value)
