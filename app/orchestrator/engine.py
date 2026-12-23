from app.agents.errors import (
    AgentExecutionError,
    AgentNotFoundError,
    AgentUnavailableError,
    AgentValidationError,
)
from app.agents.registry import AgentRegistry
from app.artifacts.manifest import ArtifactManifest
from app.models.budget import ModelBudget
from app.orchestrator.delivery import CODE_CAPABILITY, VerifiedDelivery
from app.repositories.base import ExecutionRepository
from app.repositories.in_memory import InMemoryExecutionRepository
from app.schemas.task import (
    AgentContext,
    ExecutionRecord,
    TaskRequest,
    TaskStatus,
    utc_now,
)
from app.workflow.state_machine import WorkflowStateMachine
from app.workspaces.base import WorkspaceManager


def _describe_error(exc: Exception) -> str:
    """Return the message plus attached notes, such as cleanup failures."""
    parts = [str(exc), *getattr(exc, "__notes__", ())]
    return "\n".join(part for part in parts if part)


class Orchestrator:

    def __init__(
        self,
        registry: AgentRegistry,
        repository: ExecutionRepository | None = None,
        workspace_manager: WorkspaceManager | None = None,
        delivery: VerifiedDelivery | None = None,
        budget: ModelBudget | None = None,
    ):
        """Without a delivery, agents that write code are BLOCKED.

        With the budget that the agents' models use, each record's
        output["cost"] shows what the attempt cost, also when it failed.
        """
        self.registry = registry
        self.repository = (
            repository or InMemoryExecutionRepository()
        )
        self.workspace_manager = workspace_manager
        self.delivery = delivery
        self.budget = budget

    def execute(self, task: TaskRequest) -> ExecutionRecord:

        state_machine = WorkflowStateMachine()
        first_call = len(self.budget.calls) if self.budget else 0

        context = AgentContext(
            task_id=task.task_id,
            metadata=dict(task.metadata),
        )

        record = ExecutionRecord(
            task_id=task.task_id,
            agent_name=task.agent_name,
            status=state_machine.current_status,
            execution_id=context.execution_id,
            correlation_id=context.correlation_id,
        )

        # Persist initial PENDING state.
        self.repository.create(record)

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

            self.repository.update(record)

        try:
            agent = self.registry.get(task.agent_name)
            writes_code = CODE_CAPABILITY in agent.manifest.capabilities
            if writes_code and self.delivery is None:
                raise AgentUnavailableError(
                    f"Agent '{agent.name}' writes code, and no independent "
                    "verification is configured to check it"
                )

            if self.workspace_manager is not None:
                workspace = self.workspace_manager.create_workspace(
                    context.execution_id
                )
                context.workspace_path = workspace
                context.workspace_manager = self.workspace_manager
                record.workspace_path = str(workspace)

            transition(
                TaskStatus.RUNNING,
                "Agent resolved; execution started",
            )

            if writes_code:
                result = self.delivery.run(agent, task, context)
            else:
                result = agent.run(task, context)

            record.output = result.output
            record.error = result.error
            record.error_type = result.error_type
            if (
                result.status == TaskStatus.FAILED
                and record.error_type is None
            ):
                record.error_type = AgentExecutionError.__name__

            if context.workspace_path is not None:
                manifest = ArtifactManifest.collect_from_workspace(
                    execution_id=context.execution_id,
                    workspace_path=context.workspace_path,
                )
                manifest.save()
                record.artifacts = [
                    entry.to_dict() for entry in manifest.artifacts
                ]

            transition(
                result.status,
                "Agent execution completed",
            )

        except (
            AgentNotFoundError,
            AgentUnavailableError,
            AgentValidationError,
        ) as exc:

            record.error = _describe_error(exc)
            record.error_type = type(exc).__name__

            transition(
                TaskStatus.BLOCKED,
                record.error,
            )

        except Exception as exc:

            record.error = _describe_error(exc)
            record.error_type = type(exc).__name__

            transition(
                TaskStatus.FAILED,
                record.error,
            )

        finally:
            if self.budget is not None:
                record.output = {
                    **record.output,
                    "cost": self.budget.report(first_call),
                }
            record.completed_at = utc_now()
            self.repository.update(record)

        return record

    def get_execution(
        self,
        execution_id: str,
    ) -> ExecutionRecord | None:
        return self.repository.get(execution_id)