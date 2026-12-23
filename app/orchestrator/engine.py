from app.agents.errors import (
    AgentNotFoundError,
    AgentUnavailableError,
    AgentValidationError,
)
from app.agents.registry import AgentRegistry
from app.schemas.task import (
    AgentContext,
    ExecutionRecord,
    TaskRequest,
    TaskStatus,
    utc_now,
)

class Orchestrator:

    def __init__(self, registry: AgentRegistry):
        self.registry = registry

    def execute(self, task: TaskRequest) -> ExecutionRecord:

        record = ExecutionRecord(
            task_id=task.task_id,
            agent_name=task.agent_name,
            status=TaskStatus.PENDING,
        )

        context = AgentContext(
            task_id=task.task_id,
            metadata=dict(task.metadata),
        )

        record.execution_id = context.execution_id
        record.correlation_id = context.correlation_id
        record.started_at = utc_now()
        record.status = TaskStatus.RUNNING

        try:
            agent = self.registry.get(task.agent_name)

            result = agent.run(task, context)

            record.status = result.status
            record.output = result.output
            record.error = result.error

        except (
            AgentNotFoundError,
            AgentUnavailableError,
            AgentValidationError,
        ) as exc:
            record.status = TaskStatus.BLOCKED
            record.error = str(exc)
            record.error_type = type(exc).__name__

        except Exception as exc:
            record.status = TaskStatus.FAILED
            record.error = str(exc)
            record.error_type = type(exc).__name__

        finally:
            record.completed_at = utc_now()

        return record