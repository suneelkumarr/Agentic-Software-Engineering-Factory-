import json
from abc import abstractmethod
from typing import Any, Callable

from app.agents.base import BaseAgent
from app.agents.errors import AgentExecutionError
from app.models.base import LanguageModel, ModelMessage, ModelRequest
from app.models.errors import (
    ModelConfigurationError,
    ModelError,
    ModelOutputError,
    ModelUnavailableError,
)
from app.schemas.task import (
    AgentContext,
    AgentResult,
    TaskRequest,
    TaskStatus,
)
from app.verification.contracts import InvalidAnswerError


class ModelAgent(BaseAgent):
    """An agent whose whole job is one checked, structured model answer.

    DONE means that the answer follows its contract, not that the work under
    review is good. The answer is in output["answer"].
    """

    def __init__(
        self,
        model: LanguageModel | None,
        name: str,
        description: str,
        capability: str,
        max_attempts: int = 3,
    ):
        super().__init__(
            name=name,
            description=description,
            capabilities=(capability,),
            tags=("verification",),
        )
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._model = model
        self._max_attempts = max_attempts

    @abstractmethod
    def build_request(
        self, task: TaskRequest, context: AgentContext
    ) -> tuple[ModelRequest, Callable[[Any], Any]]:
        """Return the request, and the parser for its decoded JSON answer.

        The parser returns an object with to_dict(), or raises
        InvalidAnswerError. A missing input raises KeyError.
        """

    def execute(self, task: TaskRequest, context: AgentContext) -> AgentResult:
        if self._model is None:
            return AgentResult(
                TaskStatus.BLOCKED,
                error=f"No model is configured for the {self.name} agent; "
                "set MODEL_PROVIDER",
            )
        try:
            request, parse = self.build_request(task, context)
        except KeyError as exc:
            return AgentResult(
                TaskStatus.BLOCKED,
                error=f"The {self.name} agent was not given {exc}",
            )

        messages = list(request.messages)
        output: dict[str, Any] = {"agent": self.name, "usage": {}}
        problem = ""
        for _ in range(self._max_attempts):
            answer = "(no usable response)"
            try:
                response = self._model.generate(
                    ModelRequest(
                        request.system, tuple(messages), request.response_schema
                    )
                )
                answer = response.text or "(empty response)"
                output["model"] = response.model
                for name, count in response.usage.items():
                    output["usage"][name] = output["usage"].get(name, 0) + count
                output["answer"] = parse(_decode(response.text)).to_dict()
                return AgentResult(TaskStatus.DONE, output)
            except (ModelOutputError, InvalidAnswerError) as exc:
                problem = str(exc)
            except ModelConfigurationError as exc:
                return AgentResult(TaskStatus.BLOCKED, output, str(exc))
            except ModelUnavailableError as exc:
                # Raised rather than returned, so that the worker retries it.
                raise AgentExecutionError(str(exc)) from exc
            except ModelError as exc:
                return AgentResult(
                    TaskStatus.FAILED, output, str(exc), type(exc).__name__
                )
            messages += [
                ModelMessage("assistant", answer),
                ModelMessage(
                    "user",
                    f"The answer was rejected. {problem}\n\n"
                    "Fix this and return the complete answer.",
                ),
            ]

        return AgentResult(
            TaskStatus.FAILED,
            output,
            f"The {self.name} agent gave no usable answer after "
            f"{self._max_attempts} attempts. {problem}",
            InvalidAnswerError.__name__,
        )


def _decode(text: str) -> Any:
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise InvalidAnswerError(f"It is not valid JSON: {exc}") from exc


def describe_files(files: dict[str, str]) -> str:
    """Put untrusted files in a prompt as JSON, which they cannot break out of."""
    return "The files, as a JSON object of path to content:\n" + json.dumps(
        files, ensure_ascii=False
    )
