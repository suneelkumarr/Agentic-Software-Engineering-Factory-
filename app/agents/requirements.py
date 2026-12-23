from app.agents.model_agent import ModelAgent
from app.models.base import LanguageModel, ModelMessage, ModelRequest
from app.verification.contracts import REQUIREMENTS_SCHEMA, Requirements

SYSTEM_PROMPT = """\
You are the requirements agent of a software engineering platform. Turn the \
user's task into requirements for a Python implementation. A developer will \
implement them, and a tester who never sees the code will test them, so they \
must agree on every name and behavior from your answer alone.

- criteria: the acceptance criteria, at most 20. Each is one specific behavior \
that can be observed by calling the interface, with exact values, types, \
rounding and exception classes where they matter. Cover error cases. Do not \
add features the task does not ask for.
- interface: the public modules. Give the importable module name and, as valid \
Python, the signatures with type hints, using ... as the body. Include the \
exception classes that callers see, and the return types in full, such as the \
keys of a returned dict.
- assumptions: choices you made where the task is unclear. Leave it empty when \
there are none.
- The implementation can use only the standard library, and has no network, \
credentials or user input.
"""


class RequirementsAgent(ModelAgent):
    """Turns a task into acceptance criteria and a public interface."""

    def __init__(self, model: LanguageModel | None = None, max_attempts: int = 3):
        super().__init__(
            model,
            name="requirements",
            description="Extracts acceptance criteria from a task",
            capability="requirements_analysis",
            max_attempts=max_attempts,
        )

    def build_request(self, task, context):
        request = ModelRequest(
            SYSTEM_PROMPT,
            (ModelMessage("user", task.description),),
            REQUIREMENTS_SCHEMA,
        )
        return request, Requirements.parse
