from app.agents.base import BaseAgent
from app.schemas.task import (
    AgentContext,
    AgentResult,
    TaskRequest,
    TaskStatus,
)

class DeveloperAgent(BaseAgent):

    def __init__(self):
        super().__init__(
            name="developer",
            description="Handles software development tasks",
            version="1.0.0",
            capabilities=(
                "python_development",
                "api_development",
                "code_implementation",
            ),
            tags=(
                "engineering",
                "backend",
                "development",
            ),
        )

    def execute(
        self,
        task: TaskRequest,
        context: AgentContext,
    ) -> AgentResult:

        if context.workspace_path is not None:
            (context.workspace_path / "task_summary.md").write_text(
                f"# Task {context.task_id}\n\n"
                f"{task.description}\n\n"
                "Written by the placeholder Developer Agent. "
                "No code was generated.\n",
                encoding="utf-8",
            )

        return AgentResult(
            status=TaskStatus.DONE,
            output={
                "agent": self.name,
                "version": self.manifest.version,
                "capabilities": list(
                    self.manifest.capabilities
                ),
                "task_id": context.task_id,
                "execution_id": context.execution_id,
                "task_description": task.description,
                "message": (
                    "Task processed by placeholder Developer Agent. "
                    "Real code generation is not integrated yet."
                ),
            },
        )