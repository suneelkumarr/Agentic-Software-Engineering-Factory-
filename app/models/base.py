"""Provider-neutral contract between agents and language models."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal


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


@dataclass(frozen=True)
class ModelResponse:
    text: str
    # The model that answered, which can differ from the one requested.
    model: str
    usage: dict[str, int] = field(default_factory=dict)


class LanguageModel(ABC):
    """Implement this to add a provider.

    generate() must raise a ModelError subclass for every provider failure, so
    that callers never depend on a provider's own exception types.
    """

    @abstractmethod
    def generate(self, request: ModelRequest) -> ModelResponse:
        raise NotImplementedError
