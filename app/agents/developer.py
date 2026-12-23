import json
from pathlib import Path
from typing import Any

from app.agents.base import BaseAgent
from app.agents.code_proposal import (
    CODE_PROPOSAL_SCHEMA,
    CodeProposal,
    InvalidProposalError,
)
from app.agents.errors import AgentExecutionError
from app.models.base import LanguageModel, ModelMessage, ModelRequest
from app.models.errors import (
    ModelConfigurationError,
    ModelError,
    ModelOutputError,
    ModelOutputTruncatedError,
    ModelUnavailableError,
)
from app.sandbox import SandboxUnavailableError
from app.schemas.task import (
    AgentContext,
    AgentResult,
    TaskRequest,
    TaskStatus,
)
from app.verification.pytest_runner import PytestRunner, TestReport
from app.workspaces.base import WorkspaceManager

SYSTEM_PROMPT = """\
You are the developer agent of a software engineering platform. Implement the \
user's task in Python and write pytest tests that check the behavior it asks for.

Your files are written to an empty workspace and the tests are run there. The \
task succeeds only if they pass, so the tests must exercise the real \
implementation, including its error cases.

- Return the complete set of files every time, also when you fix a problem. \
Files you leave out are removed.
- Paths are relative to the workspace root, which is on the import path.
- Name test files test_*.py. Do not write a conftest.py.
- Use only the standard library and pytest. Nothing else is installed.
- When acceptance criteria and a public interface are given, implement them \
exactly. Independent tests that you cannot see and reviewers check them \
afterwards, so solve the general problem rather than the examples you know of.
- Tests must not need the network, credentials or user input.
- Tests run in a sandbox with limited time, memory, disk and output. Files \
they create belong in pytest's tmp_path.
"""


class DeveloperAgent(BaseAgent):
    """Writes code with a language model and proves it by running its tests.

    The model proposes files, which are written to the execution's workspace
    and tested. Failures go back to the model for a bounded number of attempts.
    DONE means that the agent's own tests passed. That is its claim, not proof:
    the same model wrote the tests, and the code can falsify their report. The
    independent checks in VerifiedDelivery decide about the execution.

    With "files" and "problems" in the context's inputs, it continues from that
    code and fixes the problems.
    """

    def __init__(
        self,
        model: LanguageModel | None = None,
        test_runner: PytestRunner | None = None,
        max_attempts: int = 3,
    ):
        super().__init__(
            name="developer",
            description="Handles software development tasks",
            version="2.0.0",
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
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")

        self._model = model
        self._test_runner = test_runner or PytestRunner()
        self._max_attempts = max_attempts

    def execute(
        self,
        task: TaskRequest,
        context: AgentContext,
    ) -> AgentResult:

        if self._model is None:
            return self._blocked(
                "No model is configured for the developer agent; "
                "set MODEL_PROVIDER"
            )
        manager = context.workspace_manager
        if context.workspace_path is None or manager is None:
            return self._blocked("The developer agent needs a workspace")
        try:
            # Checked first, so that no model call is paid for in vain.
            self._test_runner.check_available()
        except SandboxUnavailableError as exc:
            return self._blocked(str(exc))

        workspace = Path(context.workspace_path)
        messages = [ModelMessage("user", self._describe(task, context))]
        written: dict[str, str] = dict(context.inputs.get("files", {}))
        if written:
            messages += self._feedback(
                self._as_answer(written),
                "Independent checks found these problems:\n\n"
                + "\n\n".join(context.inputs["problems"]),
            )
        report: TestReport | None = None
        problem = ""
        output: dict[str, Any] = {
            "agent": self.name,
            "version": self.manifest.version,
            "task_id": context.task_id,
            "execution_id": context.execution_id,
            "usage": {},
        }

        for attempt in range(1, self._max_attempts + 1):
            output["attempts"] = attempt
            try:
                response = self._model.generate(
                    ModelRequest(
                        system=SYSTEM_PROMPT,
                        messages=tuple(messages),
                        response_schema=CODE_PROPOSAL_SCHEMA,
                    )
                )
            except ModelOutputError as exc:
                # Repeating the same request would pay for the same failure.
                problem = f"The response was unusable. {exc}"
                if isinstance(exc, ModelOutputTruncatedError):
                    problem += "\nWrite a shorter solution with fewer, smaller files."
                messages += self._feedback("(no usable response)", problem)
                continue
            except ModelConfigurationError as exc:
                return self._blocked(str(exc), output)
            except ModelUnavailableError as exc:
                # Raised rather than returned, so that the worker retries it.
                raise AgentExecutionError(str(exc)) from exc
            except ModelError as exc:
                return self._failed(str(exc), type(exc).__name__, output)

            output["model"] = response.model
            for name, count in response.usage.items():
                output["usage"][name] = output["usage"].get(name, 0) + count

            try:
                proposal = CodeProposal.parse(response.text)
            except InvalidProposalError as exc:
                problem = f"The response was rejected. {exc}"
            else:
                self._write_files(
                    manager, context.execution_id, proposal.files, written
                )
                written = proposal.files
                try:
                    report = self._test_runner.run(
                        workspace, proposal.test_paths
                    )
                except SandboxUnavailableError as exc:
                    return self._blocked(str(exc), output)
                output.update(
                    summary=proposal.summary,
                    files=sorted(proposal.files),
                    tests=report.to_dict(),
                )
                if report.success:
                    return AgentResult(TaskStatus.DONE, output)
                problem = (
                    "The tests did not pass "
                    f"({report.passed} passed, {report.failed} failed, "
                    f"{report.skipped} skipped).\n{report.output}"
                )

            messages += self._feedback(
                response.text or "(empty response)", problem
            )

        return self._failed(
            f"No verified code after {self._max_attempts} attempts. {problem}",
            "VerificationFailedError",
            output,
        )

    @staticmethod
    def _describe(task: TaskRequest, context: AgentContext) -> str:
        requirements = context.inputs.get("requirements")
        if requirements is None:
            return task.description
        return f"{task.description}\n\n{requirements.describe()}"

    @staticmethod
    def _as_answer(files: dict[str, str]) -> str:
        return json.dumps(
            {
                "summary": "The current code",
                "files": [
                    {"path": path, "content": content}
                    for path, content in files.items()
                ],
            }
        )

    @staticmethod
    def _feedback(answer: str, problem: str) -> list[ModelMessage]:
        return [
            ModelMessage("assistant", answer),
            ModelMessage(
                "user",
                f"{problem}\n\nFix this and return the complete set of files.",
            ),
        ]

    @staticmethod
    def _failed(
        reason: str,
        error_type: str,
        output: dict[str, Any],
    ) -> AgentResult:
        # The retry policy does not know these types, so it does not pay for
        # another full round of model calls.
        return AgentResult(TaskStatus.FAILED, output, reason, error_type)

    @staticmethod
    def _blocked(
        reason: str,
        output: dict[str, Any] | None = None,
    ) -> AgentResult:
        return AgentResult(TaskStatus.BLOCKED, output or {}, reason)

    @staticmethod
    def _write_files(
        manager: WorkspaceManager,
        execution_id: str,
        files: dict[str, str],
        previous: dict[str, str],
    ) -> None:
        # The manager refuses paths and symlinks that leave the
        # workspace, whatever the proposal or an earlier test run did.
        for path in previous.keys() - files.keys():
            manager.delete_file(execution_id, path)
        for path, content in files.items():
            manager.write_file(execution_id, path, content)
