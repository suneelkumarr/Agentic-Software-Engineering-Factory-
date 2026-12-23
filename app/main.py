from app.agents.developer import DeveloperAgent
from app.agents.registry import AgentRegistry
from app.core.config import settings
from app.orchestrator.engine import Orchestrator
from app.schemas.task import TaskRequest
from app.repositories.sqlite import SQLiteExecutionRepository

def create_application() -> Orchestrator:

    registry = AgentRegistry()
    registry.register(DeveloperAgent())

    repository = SQLiteExecutionRepository(
        "data/executions.db"
    )

    return Orchestrator(
        registry=registry,
        repository=repository,
    )

def main():

    print(f"\n{settings.app_name}")
    print("=" * 50)

    orchestrator = create_application()

    print("\nRegistered Agents")

    for agent in orchestrator.registry.list_agents():
        print(agent)

    task = TaskRequest(
        description="Create a refund REST API with unit tests",
        agent_name="developer",
        metadata={
            "priority": "high",
            "language": "python",
        },
    )

    result = orchestrator.execute(task)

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
    print("\nPersisted execution")
    print(
        orchestrator.get_execution(result.execution_id)
    )

if __name__ == "__main__":
    main()