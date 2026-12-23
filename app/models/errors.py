from decimal import Decimal


class ModelError(Exception):
    """Base exception for model failures. Not worth retrying by default.

    A failed call can cost money too. cost_usd is None when that is unknown.
    """

    def __init__(self, message: str = "", cost_usd: Decimal | None = None):
        super().__init__(message)
        self.cost_usd = cost_usd


class ModelConfigurationError(ModelError):
    """A person must fix the setup: credentials, model name or package."""


class ModelBudgetExceededError(ModelConfigurationError):
    """The call was not made, because it could exceed the budget."""


class ModelUnavailableError(ModelError):
    """The provider cannot answer right now. A later retry may succeed."""


class ModelRefusedError(ModelError):
    """The model declined the request."""


class ModelOutputError(ModelError):
    """The model answered, but the answer is incomplete or unusable.

    The same request would likely fail the same way, so callers should tell the
    model what was wrong instead of repeating it. The message is written to be
    passed on. An answer interrupted by the provider is a ModelUnavailableError.
    """


class ModelOutputTruncatedError(ModelOutputError):
    """The answer hit a length limit, so a shorter one may succeed."""
