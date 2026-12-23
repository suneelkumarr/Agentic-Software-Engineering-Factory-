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
        )

    def execute(
        self,
        task: TaskRequest,
        context: AgentContext,
    ) -> AgentResult:

        return AgentResult(
            status=TaskStatus.DONE,
            output={
                "agent": self.name,
                "task_id": context.task_id,
                "execution_id": context.execution_id,
                "task_description": task.description,
                "message": (
                    "Task processed by Developer Agent. "
                    "Real code generation is planned for a later phase."
                ),
            },
        )