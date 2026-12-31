import json

from app.agents.base import BaseAgent
from app.agents.developer import DeveloperAgent
from app.agents.requirements import RequirementsAgent
from app.agents.reviewer import ReviewerAgent, SecurityAgent
from app.agents.tester import TesterAgent
from app.models import FakeModel, ModelError
from app.schemas.task import AgentResult, TaskStatus


class CompletingAgent(BaseAgent):
    """Always succeeds, for tests about the code around an agent.

    It takes the developer's name but does not claim to write code, so its
    results need no independent verification.
    """

    def __init__(self):
        super().__init__(name="developer", description="Does nothing")

    def execute(self, task, context):
        return AgentResult(status=TaskStatus.DONE)


class UncheckedDelivery:
    """Takes a coding agent's word, for tests about that agent alone."""

    def run(self, agent, task, context):
        return agent.run(task, context)


GOOD_CODE = {
    "calc.py": "def add(a, b):\n    return a + b\n",
    "test_calc.py": (
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"
    ),
}
# Passes its own test and is still wrong.
WRONG_CODE = {
    "calc.py": "def add(a, b):\n    return 5\n",
    "test_calc.py": GOOD_CODE["test_calc.py"],
}


def case(criterion="AC1", expression="add(20, 22)", expected="42", raises=""):
    return {
        "criterion": criterion,
        "setup": "from calc import add",
        "expression": expression,
        "expected_json": expected,
        "raises": raises,
    }


class FakeFactory:
    """All agents of the factory, each with its own scripted model.

    Each script is a list of answers. The last one repeats.
    """

    def __init__(self, **scripts):
        defaults = {
            "requirements": [
                {
                    "criteria": ["add returns the sum of two numbers"],
                    "interface": [
                        {
                            "module": "calc",
                            "declarations": "def add(a: int, b: int) -> int: ...",
                        }
                    ],
                    "assumptions": [],
                }
            ],
            "tester": [{"cases": [case()]}],
            "developer": [GOOD_CODE],
            "reviewer": [self.review()],
            "security": [{"summary": "Checked", "findings": []}],
        }
        self.models = {
            name: FakeModel(self._player(scripts.get(name, script)))
            for name, script in defaults.items()
        }
        self.models["developer"].name = "fake-writer"

    @staticmethod
    def review(met=True, findings=()):
        return {
            "summary": "Checked",
            "criteria": [{"id": "AC1", "met": met, "reason": "It says so"}],
            "findings": list(findings),
        }

    @staticmethod
    def _player(script):
        remaining = list(script)

        def reply(request):
            answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]
            if isinstance(answer, (str, ModelError)):
                return answer
            if "calc.py" in answer:
                files = [{"path": p, "content": c} for p, c in answer.items()]
                answer = {"summary": "Adds numbers", "files": files}
            return json.dumps(answer)

        return reply

    def agents(self):
        return [
            RequirementsAgent(self.models["requirements"]),
            TesterAgent(self.models["tester"]),
            DeveloperAgent(self.models["developer"]),
            ReviewerAgent(self.models["reviewer"]),
            SecurityAgent(self.models["security"]),
        ]

    def calls(self, name):
        return len(self.models[name].requests)

    def prompts(self, name):
        """Everything the agent's model was ever sent."""
        return "\n".join(
            message.content
            for request in self.models[name].requests
            for message in request.messages
        )
