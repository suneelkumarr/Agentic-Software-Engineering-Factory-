from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4
from pathlib import Path

from app.workspaces.base import WorkspaceManager

def utc_now() -> datetime:
    return datetime.now(timezone.utc)

class TaskStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DONE = "DONE"
    NO_OP = "NO_OP"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"

@dataclass
class AgentContext:
    task_id: str
    execution_id: str = field(default_factory=lambda: str(uuid4()))
    correlation_id: str = field(default_factory=lambda: str(uuid4()))
    metadata: dict[str, Any] = field(default_factory=dict)
    started_at: datetime = field(default_factory=utc_now)
    workspace_path: Path | None = None
    # Manages workspace_path, under this execution_id.
    workspace_manager: WorkspaceManager | None = None
    # What earlier steps hand to this agent, and all that it may know of them.
    inputs: dict[str, Any] = field(default_factory=dict)

@dataclass
class TaskRequest:
    description: str
    agent_name: str
    metadata: dict[str, Any] = field(default_factory=dict)
    task_id: str = field(default_factory=lambda: str(uuid4()))
    attempt: int = 0
    retry_history: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self):
        if not isinstance(self.description, str):
            raise TypeError("description must be a string")

        if not self.description.strip():
            raise ValueError("description cannot be empty")

        if not isinstance(self.agent_name, str):
            raise TypeError("agent_name must be a string")

        if not self.agent_name.strip():
            raise ValueError("agent_name cannot be empty")

        if not isinstance(self.metadata, dict):
            raise TypeError("metadata must be a dictionary")

        if not isinstance(self.attempt, int) or isinstance(self.attempt, bool):
            raise TypeError("attempt must be an integer")

        if self.attempt < 0:
            raise ValueError("attempt cannot be negative")

        if not isinstance(self.retry_history, list):
            raise TypeError("retry_history must be a list")

        self.description = self.description.strip()
        self.agent_name = self.agent_name.strip().lower()

@dataclass
class AgentResult:
    status: TaskStatus
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    # Classifies a failure for the retry policy, e.g. "TimeoutError".
    error_type: str | None = None

    def __post_init__(self):
        if not isinstance(self.status, TaskStatus):
            raise TypeError("status must be a TaskStatus")

        terminal_states = {
            TaskStatus.DONE,
            TaskStatus.NO_OP,
            TaskStatus.BLOCKED,
            TaskStatus.FAILED,
        }

        if self.status not in terminal_states:
            raise ValueError("Agent result must have a terminal status")

        if not isinstance(self.output, dict):
            raise TypeError("output must be a dictionary")

        if self.status in {TaskStatus.BLOCKED, TaskStatus.FAILED}:
            if not self.error:
                raise ValueError(
                    "BLOCKED and FAILED results require an error"
                )

        if self.status in {TaskStatus.DONE, TaskStatus.NO_OP}:
            if self.error is not None:
                raise ValueError(
                    "Successful results cannot contain an error"
                )
            if self.error_type is not None:
                raise ValueError(
                    "Successful results cannot contain an error_type"
                )

@dataclass
class ExecutionRecord:
    task_id: str
    agent_name: str
    status: TaskStatus
    created_at: datetime = field(default_factory=utc_now)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    execution_id: str | None = None
    correlation_id: str | None = None
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    error_type: str | None = None
    state_history: list[dict] = field(default_factory=list)
    workspace_path: str | None = None
    artifacts: list[dict[str, Any]] = field(default_factory=list)

    @property
    def duration_seconds(self) -> float | None:
        if self.started_at is None or self.completed_at is None:
            return None

        return (
            self.completed_at - self.started_at
        ).total_seconds()