from app.agents.developer import DeveloperAgent
from app.schemas.task import AgentResult, TaskStatus


class CompletingAgent(DeveloperAgent):
    """Always succeeds, for tests about the code around an agent."""

    def execute(self, task, context):
        return AgentResult(status=TaskStatus.DONE)
