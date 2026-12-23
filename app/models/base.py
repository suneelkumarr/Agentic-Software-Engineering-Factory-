"""Provider-neutral contract between agents and language models."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from app.models.errors import ModelConfigurationError


@dataclass(frozen=True)
class ModelMessage:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class ModelRequest:
    """A complete request. Models are stateless, so it carries the history."""

    system: str
    messages: tuple[ModelMessage, ...]
    # JSON schema the response text must follow, when the caller needs JSON.
    response_schema: dict[str, Any] | None = None
    # Shortens the model's own limit on the answer, for example to save money.
    max_output_tokens: int | None = None


@dataclass(frozen=True)
class ModelResponse:
    text: str
    # The model that answered, which can differ from the one requested.
    model: str
    usage: dict[str, int] = field(default_factory=dict)
    # None when the cost is unknown.
    cost_usd: Decimal | None = None


@dataclass(frozen=True)
class CostBound:
    """The most that a request can cost, which depends on the answer's length."""

    input_usd: Decimal
    usd_per_output_token: Decimal
    max_output_tokens: int

    def total(self, output_tokens: int) -> Decimal:
        return self.input_usd + self.usd_per_output_token * output_tokens


class LanguageModel(ABC):
    """Implement this to add a provider.

    generate() must raise a ModelError subclass for every provider failure, so
    that callers never depend on a provider's own exception types.
    """

    @abstractmethod
    def generate(self, request: ModelRequest) -> ModelResponse:
        raise NotImplementedError

    def cost_bound(self, request: ModelRequest) -> CostBound:
        """Return an upper bound, without a paid call. Needed for a budget."""
        raise ModelConfigurationError(
            f"{type(self).__name__} cannot tell what a call costs, "
            "so no budget can limit it"
        )
