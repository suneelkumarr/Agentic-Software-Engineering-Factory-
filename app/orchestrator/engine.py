from datetime import datetime, timezone

from app.agents.registry import AgentRegistry
from app.schemas.task import (
    ExecutionRecord,
    TaskRequest,
    TaskStatus,
)

class Orchestrator:

    def __init__(self, registry: AgentRegistry):
        self.registry = registry

    def execute(self, task: TaskRequest) -> ExecutionRecord:

        record = ExecutionRecord(
            task_id=task.task_id,
            agent_name=task.agent_name,
            status=TaskStatus.PENDING,
            created_at=datetime.now(timezone.utc),
        )

        try:
            # Step 1: Discover agent
            agent = self.registry.get(task.agent_name)

            # Step 2: Start execution
            record.status = TaskStatus.RUNNING
            record.started_at = datetime.now(timezone.utc)

            # Step 3: Execute agent
            result = agent.execute(task)

            # Step 4: Store structured result
            record.status = result.status
            record.output = result.output
            record.error = result.error

        except KeyError as exc:
            record.status = TaskStatus.BLOCKED
            record.error = str(exc)

        except Exception as exc:
            record.status = TaskStatus.FAILED
            record.error = f"{type(exc).__name__}: {exc}"

        finally:
            record.completed_at = datetime.now(timezone.utc)

        return record