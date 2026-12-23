"""A hard limit on what model calls may cost."""

import logging
import os
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from threading import Lock
from typing import Any, Mapping

from app.models.base import LanguageModel, ModelRequest, ModelResponse
from app.models.errors import (
    ModelBudgetExceededError,
    ModelConfigurationError,
    ModelError,
)

logger = logging.getLogger(__name__)

BUDGET_VARIABLE = "MODEL_BUDGET_USD"
DEFAULT_BUDGET_USD = Decimal(5)

# A call that can afford less than this is not made: its answer would probably
# be cut off, and still be paid for.
MIN_OUTPUT_TOKENS = 16_000


@dataclass(frozen=True)
class ModelCall:
    agent: str
    cost_usd: Decimal
    # False when the provider did not report the usage. The cost is then the
    # most that the call can have cost.
    exact: bool


class ModelBudget:
    """Counts the cost of every model call and stops before the limit.

    Each call first reserves the most it can cost. A call that does not fit gets
    a shorter answer limit, and is refused when even that does not fit. So the
    limit holds however long the answers turn out to be.

    The budget lasts as long as this object. Tasks and their retries share it,
    and restarting the process starts a new one.
    """

    def __init__(self, limit_usd: Decimal | int | str):
        self.limit_usd = _parse_limit(limit_usd)
        self._lock = Lock()
        self._reserved = Decimal(0)
        self._calls: list[ModelCall] = []

    @property
    def calls(self) -> tuple[ModelCall, ...]:
        return tuple(self._calls)

    @property
    def spent_usd(self) -> Decimal:
        return sum((call.cost_usd for call in self.calls), Decimal(0))

    def reserve(self, model: LanguageModel, request: ModelRequest) -> tuple[Decimal, int]:
        """Set money aside for a call. Return the amount and its output limit."""
        bound = model.cost_bound(request)
        needed = min(MIN_OUTPUT_TOKENS, bound.max_output_tokens)
        with self._lock:
            free = self.limit_usd - self.spent_usd - self._reserved
            affordable = int((free - bound.input_usd) / bound.usd_per_output_token)
            tokens = min(affordable, bound.max_output_tokens)
            if tokens < needed:
                raise ModelBudgetExceededError(
                    f"The model budget of {_dollars(self.limit_usd)} has "
                    f"{_dollars(free)} left, and the next call could cost up to "
                    f"{_dollars(bound.total(needed))}. "
                    f"Raise {BUDGET_VARIABLE} to continue"
                )
            amount = bound.total(tokens)
            self._reserved += amount
        return amount, tokens

    def settle(self, agent: str, reserved: Decimal, cost: Decimal | None) -> None:
        """Replace a reservation by the real cost, or keep it when unknown."""
        if cost is not None and cost > reserved:
            logger.warning(
                "A model call of %s cost %s, more than the %s expected at most",
                agent,
                _dollars(cost),
                _dollars(reserved),
            )
        with self._lock:
            self._reserved -= reserved
            self._calls.append(
                ModelCall(agent, reserved if cost is None else cost, cost is not None)
            )

    def report(self, first_call: int = 0) -> dict[str, Any]:
        """Describe the calls from first_call on, as JSON-compatible values."""
        calls = self.calls[first_call:]
        by_agent: dict[str, Decimal] = {}
        for call in calls:
            by_agent[call.agent] = by_agent.get(call.agent, 0) + call.cost_usd
        return {
            "cost_usd": _number(sum(call.cost_usd for call in calls)),
            "calls": len(calls),
            "calls_with_estimated_cost": sum(not call.exact for call in calls),
            "by_agent_usd": {name: _number(v) for name, v in by_agent.items()},
            "budget_usd": _number(self.limit_usd),
            "budget_spent_usd": _number(self.spent_usd),
        }


class BudgetedModel(LanguageModel):
    """Makes one agent's calls to a model count against a budget."""

    def __init__(self, model: LanguageModel, budget: ModelBudget, agent: str):
        self._model = model
        self._budget = budget
        self._agent = agent

    def cost_bound(self, request: ModelRequest):
        return self._model.cost_bound(request)

    def generate(self, request: ModelRequest) -> ModelResponse:
        reserved, tokens = self._budget.reserve(self._model, request)
        cost = None
        try:
            response = self._model.generate(
                replace(request, max_output_tokens=tokens)
            )
            cost = response.cost_usd
            return response
        except ModelError as exc:
            cost = exc.cost_usd
            raise
        finally:
            self._budget.settle(self._agent, reserved, cost)


def create_budget_from_env(env: Mapping[str, str] | None = None) -> ModelBudget:
    env = os.environ if env is None else env
    return ModelBudget(env.get(BUDGET_VARIABLE, "").strip() or DEFAULT_BUDGET_USD)


def _parse_limit(value: Decimal | int | str) -> Decimal:
    try:
        limit = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        limit = Decimal("NaN")
    if not limit.is_finite() or limit <= 0:
        # A typo must not quietly remove the limit.
        raise ModelConfigurationError(
            f"The model budget must be a positive amount in dollars, not {value!r}"
        )
    return limit


def _number(value: Decimal | int) -> float:
    return round(float(value), 6)


def _dollars(value: Decimal) -> str:
    return f"${value:.2f}"
