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
from app.workflow.state_machine import WorkflowStateMachine

class Orchestrator:

    def __init__(self, registry: AgentRegistry):
        self.registry = registry

    def execute(self, task: TaskRequest) -> ExecutionRecord:

        state_machine = WorkflowStateMachine()

        record = ExecutionRecord(
            task_id=task.task_id,
            agent_name=task.agent_name,
            status=state_machine.current_status,
        )

        context = AgentContext(
            task_id=task.task_id,
            metadata=dict(task.metadata),
        )

        record.execution_id = context.execution_id
        record.correlation_id = context.correlation_id

        def transition(
            next_status: TaskStatus,
            reason: str | None = None,
        ) -> None:

            event = state_machine.transition(
                next_status,
                reason=reason,
            )

            record.status = state_machine.current_status
            record.state_history.append(event.to_dict())

            if next_status == TaskStatus.RUNNING:
                record.started_at = event.timestamp

        try:
            # Resolve agent before marking execution as RUNNING.
            agent = self.registry.get(task.agent_name)

            transition(
                TaskStatus.RUNNING,
                reason="Agent resolved; execution started",
            )

            result = agent.run(task, context)

            transition(
                result.status,
                reason="Agent execution completed",
            )

            record.output = result.output
            record.error = result.error

        except (
            AgentNotFoundError,
            AgentUnavailableError,
            AgentValidationError,
        ) as exc:

            transition(
                TaskStatus.BLOCKED,
                reason=str(exc),
            )

            record.error = str(exc)
            record.error_type = type(exc).__name__

        except Exception as exc:

            transition(
                TaskStatus.FAILED,
                reason=str(exc),
            )

            record.error = str(exc)
            record.error_type = type(exc).__name__

        finally:
            record.completed_at = utc_now()

        return record