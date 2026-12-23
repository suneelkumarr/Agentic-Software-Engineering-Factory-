class RepositoryError(Exception):
    """Base exception for repository-related failures."""


class RecordNotFoundError(RepositoryError):
    """Raised when a requested execution record does not exist."""


class DuplicateRecordError(RepositoryError):
    """Raised when attempting to insert a duplicate execution record."""

class DuplicateExecutionError(RepositoryError):
    """Execution ID already exists."""

class ExecutionNotFoundError(RepositoryError):
    """Execution record does not exist."""

class RepositorySerializationError(RepositoryError):
    """Execution record cannot be serialized."""