from dataclasses import dataclass

from app.schemas.task import TaskStatus

NON_RETRYABLE_ERROR_TYPES: frozenset[str] = frozenset({
    "AgentNotFoundError",
    "AgentUnavailableError",
    "AgentValidationError",
})

DEFAULT_RETRYABLE_ERROR_TYPES: frozenset[str] = frozenset({
    "AgentExecutionError",
    "ConnectionError",
    "KeyError",
    "OSError",
    "RuntimeError",
    "TimeoutError",
})


@dataclass(frozen=True)
class RetryPolicy:
    """Defines retry limits, fail-closed error classification, and backoff."""

    max_attempts: int = 3
    base_delay_seconds: float = 5.0
    backoff_factor: float = 2.0
    max_delay_seconds: float | None = 60.0
    retryable_statuses: frozenset[TaskStatus] = frozenset({
        TaskStatus.FAILED,
    })
    non_retryable_error_types: frozenset[str] = NON_RETRYABLE_ERROR_TYPES
    retryable_error_types: frozenset[str] = DEFAULT_RETRYABLE_ERROR_TYPES
    fail_closed_on_unknown_error: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.max_attempts, int) or isinstance(
            self.max_attempts, bool
        ):
            raise TypeError("max_attempts must be an integer")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

        if isinstance(self.base_delay_seconds, bool) or not isinstance(
            self.base_delay_seconds, (int, float)
        ):
            raise TypeError("base_delay_seconds must be a number")
        if self.base_delay_seconds < 0:
            raise ValueError("base_delay_seconds cannot be negative")

        if isinstance(self.backoff_factor, bool) or not isinstance(
            self.backoff_factor, (int, float)
        ):
            raise TypeError("backoff_factor must be a number")
        if self.backoff_factor < 1:
            raise ValueError("backoff_factor must be at least 1")

        if self.max_delay_seconds is not None:
            if isinstance(self.max_delay_seconds, bool) or not isinstance(
                self.max_delay_seconds, (int, float)
            ):
                raise TypeError("max_delay_seconds must be a number or None")
            if self.max_delay_seconds < 0:
                raise ValueError("max_delay_seconds cannot be negative")

    def is_retryable_error(
        self,
        status: TaskStatus | None = None,
        error_type: str | None = None,
    ) -> bool:
        if status is not None and status not in self.retryable_statuses:
            return False

        if error_type is not None:
            if error_type in self.non_retryable_error_types:
                return False
            if error_type in self.retryable_error_types:
                return True
            return not self.fail_closed_on_unknown_error

        # Fail closed when a failure has no error_type classification.
        if status is not None and self.fail_closed_on_unknown_error:
            return False

        return True

    def should_retry(
        self,
        attempt: int,
        status: TaskStatus | None = None,
        error_type: str | None = None,
    ) -> bool:
        if not isinstance(attempt, int) or isinstance(attempt, bool):
            raise TypeError("attempt must be an integer")
        if attempt < 1:
            raise ValueError("attempt must be at least 1")

        if attempt >= self.max_attempts:
            return False

        return self.is_retryable_error(status=status, error_type=error_type)

    def get_delay(self, attempt: int) -> float:
        if not isinstance(attempt, int) or isinstance(attempt, bool):
            raise TypeError("attempt must be an integer")
        if attempt < 1:
            raise ValueError("attempt must be at least 1")

        delay = float(self.base_delay_seconds) * (
            float(self.backoff_factor) ** (attempt - 1)
        )
        if self.max_delay_seconds is not None:
            return min(delay, float(self.max_delay_seconds))
        return delay
