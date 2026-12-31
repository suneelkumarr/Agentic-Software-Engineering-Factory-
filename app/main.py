from datetime import datetime
import logging
from pathlib import Path
import time
from typing import Callable

from app.agents.base import BaseAgent
from app.agents.developer import DeveloperAgent
from app.agents.registry import AgentRegistry
from app.agents.requirements import RequirementsAgent
from app.agents.reviewer import ReviewerAgent, SecurityAgent
from app.agents.tester import TesterAgent
from app.core.config import get_settings
from app.models import (
    BudgetedModel,
    Independence,
    LanguageModel,
    ModelBudget,
    create_budget_from_env,
    create_model_from_env,
    create_safety_check_from_env,
    create_verification_model_from_env,
)
from app.orchestrator.delivery import VerifiedDelivery
from app.orchestrator.engine import Orchestrator
from app.pipeline import Pipeline
from app.queue.dead_letter import DeadLetterQueue
from app.queue.in_memory import InMemoryTaskQueue
from app.repositories.sqlite import SQLiteExecutionRepository
from app.retry.policy import RetryPolicy
from app.retry.scheduler import RetryScheduler
from app.schemas.task import TaskRequest, utc_now
from app.workers.worker import Worker
from app.workspaces.local import LocalWorkspaceManager


def create_application(
    database_path: str | Path = "data/executions.db",
    workspace_root: str | Path = "workspaces",
    agents: list[BaseAgent] | None = None,
    retry_policy: RetryPolicy | None = None,
    clock: Callable[[], datetime] = utc_now,
    sleep: Callable[[float], None] = time.sleep,
    budget: ModelBudget | None = None,
) -> Pipeline:
    """Connect everything.

    All default agents share the budget, which MODEL_BUDGET_USD sets when it is
    not given. With your own agents, wrap their models in BudgetedModel.

    Raises ModelConfigurationError when the safety check is enabled without a
    key, or when the checking model is not independent of the writer.
    """

    if agents is None:
        budget = budget or create_budget_from_env()

        def limited(
            model: LanguageModel | None, agent: str
        ) -> LanguageModel | None:
            return model and BudgetedModel(model, budget, agent)

        checking_model = create_verification_model_from_env()
        agents = [
            RequirementsAgent(limited(checking_model, "requirements")),
            TesterAgent(limited(checking_model, "tester")),
            DeveloperAgent(limited(create_model_from_env(), "developer")),
            ReviewerAgent(limited(checking_model, "reviewer")),
            SecurityAgent(limited(checking_model, "security")),
        ]

    registry = AgentRegistry()
    for agent in agents:
        registry.register(agent)

    orchestrator = Orchestrator(
        registry=registry,
        repository=SQLiteExecutionRepository(str(database_path)),
        workspace_manager=LocalWorkspaceManager(workspace_root),
        delivery=VerifiedDelivery(
            registry,
            safety_check=create_safety_check_from_env(),
            independence=Independence.from_env(),
        ),
        budget=budget,
    )

    # The queue and worker must share one policy and one dead-letter queue.
    policy = retry_policy or RetryPolicy()
    dead_letter_queue = DeadLetterQueue()
    queue = InMemoryTaskQueue(
        dead_letter_queue=dead_letter_queue,
        retry_policy=policy,
        clock=clock,
    )
    worker = Worker(
        worker_id="worker-001",
        queue=queue,
        orchestrator=orchestrator,
        retry_policy=policy,
        retry_scheduler=RetryScheduler(policy),
        dead_letter_queue=dead_letter_queue,
        clock=clock,
    )

    return Pipeline(
        queue=queue,
        worker=worker,
        orchestrator=orchestrator,
        clock=clock,
        sleep=sleep,
    )


def main():

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    current_settings = get_settings(load_env=True)
    print(f"\n{current_settings.app_name}")
    print("=" * 50)

    pipeline = create_application()

    print("\nRegistered Agents")

    for agent in pipeline.orchestrator.registry.list_agents():
        print(agent)

    task_id = pipeline.submit(
        TaskRequest(
            description="Create a refund REST API with unit tests",
            agent_name="developer",
            metadata={
                "priority": "high",
                "language": "python",
            },
        )
    )
    print(f"\nQueued task {task_id}")

    for result in pipeline.run_until_idle():
        print("\nExecution Result")
        print("-" * 50)
        print(f"Task ID: {result.task_id}")
        print(f"Execution ID: {result.execution_id}")
        print(f"Correlation ID: {result.correlation_id}")
        print(f"Agent: {result.agent_name}")
        print(f"Status: {result.status.value}")
        print(f"Output: {result.output}")
        print(f"Error: {result.error}")
        print(f"Error Type: {result.error_type}")
        print(f"Duration: {result.duration_seconds}")
        print(f"Workspace: {result.workspace_path}")
        print("Artifacts:")
        for artifact in result.artifacts:
            print(f"  {artifact['path']} ({artifact['size_bytes']} bytes)")

    for entry in pipeline.dead_letter_queue.list_all():
        print(
            f"\nDead-lettered task {entry.task.task_id} "
            f"after {entry.attempts} attempt(s): {entry.reason}"
        )


if __name__ == "__main__":
    main()
