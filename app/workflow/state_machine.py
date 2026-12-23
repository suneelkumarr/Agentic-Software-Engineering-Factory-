from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar

from app.schemas.task import TaskStatus, utc_now
from app.workflow.errors import WorkflowTransitionError

@dataclass(frozen=True)
class StateTransition:
    from_status: TaskStatus
    to_status: TaskStatus
    timestamp: datetime
    reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "from_status": self.from_status.value,
            "to_status": self.to_status.value,
            "timestamp": self.timestamp.isoformat(),
            "reason": self.reason,
        }

class WorkflowStateMachine:

    ALLOWED_TRANSITIONS: ClassVar[
        dict[TaskStatus, frozenset[TaskStatus]]
    ] = {
        TaskStatus.PENDING: frozenset({
            TaskStatus.RUNNING,
            TaskStatus.BLOCKED,
            TaskStatus.FAILED,
        }),
        TaskStatus.RUNNING: frozenset({
            TaskStatus.DONE,
            TaskStatus.NO_OP,
            TaskStatus.BLOCKED,
            TaskStatus.FAILED,
        }),
        TaskStatus.DONE: frozenset(),
        TaskStatus.NO_OP: frozenset(),
        TaskStatus.BLOCKED: frozenset(),
        TaskStatus.FAILED: frozenset(),
    }

    def __init__(
        self,
        initial_status: TaskStatus = TaskStatus.PENDING,
    ):
        if not isinstance(initial_status, TaskStatus):
            raise TypeError("initial_status must be a TaskStatus")

        if initial_status != TaskStatus.PENDING:
            raise ValueError(
                "Workflow must start in PENDING state"
            )

        self._current_status = initial_status
        self._history: list[StateTransition] = []

    @property
    def current_status(self) -> TaskStatus:
        return self._current_status

    @property
    def history(self) -> tuple[StateTransition, ...]:
        return tuple(self._history)

    @property
    def is_terminal(self) -> bool:
        return not self.ALLOWED_TRANSITIONS[self._current_status]

    def can_transition(self, next_status: TaskStatus) -> bool:
        if not isinstance(next_status, TaskStatus):
            return False

        return next_status in self.ALLOWED_TRANSITIONS[
            self._current_status
        ]

    def transition(
        self,
        next_status: TaskStatus,
        reason: str | None = None,
    ) -> StateTransition:

        if not isinstance(next_status, TaskStatus):
            raise TypeError("next_status must be a TaskStatus")

        if reason is not None and not isinstance(reason, str):
            raise TypeError("reason must be a string or None")

        if not self.can_transition(next_status):
            raise WorkflowTransitionError(
                f"Invalid workflow transition: "
                f"{self._current_status.value} -> "
                f"{next_status.value}"
            )

        event = StateTransition(
            from_status=self._current_status,
            to_status=next_status,
            timestamp=utc_now(),
            reason=reason,
        )

        self._history.append(event)
        self._current_status = next_status

        return event