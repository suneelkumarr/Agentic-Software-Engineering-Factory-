from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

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
class TaskRequest:
    description: str
    agent_name: str
    metadata: dict[str, Any] = field(default_factory=dict)
    task_id: str = field(default_factory=lambda: str(uuid4()))

    def __post_init__(self):
        if not self.description.strip():
            raise ValueError("Task description cannot be empty")

        if not self.agent_name.strip():
            raise ValueError("Agent name cannot be empty")

@dataclass
class AgentResult:
    status: TaskStatus
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

@dataclass
class ExecutionRecord:
    task_id: str
    agent_name: str
    status: TaskStatus
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    @property
    def duration_seconds(self) -> float | None:
        if not self.started_at or not self.completed_at:
            return None

        return (
            self.completed_at - self.started_at
        ).total_seconds()