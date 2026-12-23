from app.agents.model_agent import ModelAgent
from app.models.base import LanguageModel, ModelMessage, ModelRequest
from app.verification.contracts import (
    ACCEPTANCE_SCHEMA,
    AcceptanceSuite,
    Requirements,
)

SYSTEM_PROMPT = """\
You are the tester agent of a software engineering platform. Write acceptance \
cases for Python code that you cannot see, from its requirements alone. The \
code may be wrong, so work out each expected result from the requirements.

Each case runs in a new Python process. It runs `setup`, evaluates `expression` \
and compares the value with `expected_json` outside that process, where the \
code cannot see it.

- criterion: the ID of the criterion the case checks, such as AC1. Every \
criterion needs at least one case. Use several where edge cases matter, at \
most 60 in total.
- setup: Python statements, including the imports of the interface. Do not use \
assert.
- expression: one Python expression that returns what the code produced, such \
as refund(5). Do not compare it or hint at the expected result here. Prefer \
expressions with specific results over ones that return true or false.
- expected_json: the expected value as JSON text, such as "-5" or "\\"paid\\"". \
The value of the expression must be a JSON value, so convert others with str(), \
list() or similar. Tuples count as lists and dict keys as strings. Leave it \
empty when an exception is expected.
- raises: the class name of the expected exception, such as ValueError, or \
empty. Only the expression may raise it, not the setup.
- Test only what the requirements state. Where they leave a detail open, such \
as the text of an error message, do not test it.
- Cases have no network, only the standard library, and 10 seconds each.
"""


class TesterAgent(ModelAgent):
    """Writes acceptance cases without ever seeing the implementation."""

    # Tells pytest that this is not a test class.
    __test__ = False

    def __init__(self, model: LanguageModel | None = None, max_attempts: int = 3):
        super().__init__(
            model,
            name="tester",
            description="Writes acceptance tests from the requirements",
            capability="acceptance_testing",
            max_attempts=max_attempts,
        )

    def build_request(self, task, context):
        requirements: Requirements = context.inputs["requirements"]
        request = ModelRequest(
            SYSTEM_PROMPT,
            (
                ModelMessage(
                    "user",
                    f"The task:\n{task.description}\n\n{requirements.describe()}",
                ),
            ),
            ACCEPTANCE_SCHEMA,
        )
        return request, lambda data: AcceptanceSuite.parse(data, requirements)
