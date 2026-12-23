class ModelError(Exception):
    """Base exception for model failures. Not worth retrying by default."""


class ModelConfigurationError(ModelError):
    """A person must fix the setup: credentials, model name or package."""


class ModelUnavailableError(ModelError):
    """The provider cannot answer right now. A later retry may succeed."""


class ModelRefusedError(ModelError):
    """The model declined the request."""


class ModelOutputError(ModelError):
    """The model answered, but the answer is incomplete or unusable."""
