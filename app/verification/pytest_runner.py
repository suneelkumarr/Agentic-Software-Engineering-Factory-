import shlex
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from app.sandbox import (
    SandboxBackend,
    SandboxCommand,
    SandboxLimits,
    SandboxPaths,
    SandboxResult,
    create_sandbox_from_env,
)

# How much of the end of the output is kept in the report.
OUTPUT_LIMIT = 6000

_CONFIG = "pytest.ini"
_RESULTS = "results.xml"


@dataclass(frozen=True)
class TestReport:
    """What the generated tests reported about themselves.

    The code under test runs in the same process as pytest and can falsify
    this, so it guides the developer agent but is no evidence for the quality
    gate. See AcceptanceRunner for that.
    """

    # Tells pytest that this is not a test class.
    __test__ = False

    exit_code: int | None
    passed: int
    failed: int
    skipped: int
    timed_out: bool
    output_limited: bool
    memory_limited: bool
    # Name of the backend the tests ran in.
    sandbox: str
    output: str

    @property
    def success(self) -> bool:
        """True only when tests really ran and passed.

        pytest exits with 0 when every test is skipped, so the exit code alone
        is not evidence.
        """
        return self.exit_code == 0 and self.passed > 0 and self.failed == 0

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "success": self.success}


class PytestRunner:
    """Runs a workspace's tests in a sandbox.

    Without a backend it uses the one chosen by the environment, which is
    Docker unless SANDBOX_BACKEND says otherwise.
    """

    def __init__(
        self,
        backend: SandboxBackend | None = None,
        limits: SandboxLimits = SandboxLimits(),
    ):
        self.backend = backend or create_sandbox_from_env()
        self.limits = limits

    def check_available(self) -> None:
        """Raise SandboxUnavailableError when tests cannot be run."""
        self.backend.check_available()

    def run(self, workspace: Path, test_paths: Sequence[str]) -> TestReport:
        if not test_paths:
            raise ValueError("test_paths cannot be empty")

        def arguments(paths: SandboxPaths) -> list[str]:
            return [
                "-B",
                "-P",
                "-m",
                "pytest",
                "-q",
                # pytest would otherwise save what tests print in a temporary
                # file, where the output limit cannot see it.
                "--capture=no",
                # Kept outside the workspace, so that a generated
                # configuration file is not used.
                "-c",
                str(paths.scratch / _CONFIG),
                "-o",
                f"pythonpath={shlex.quote(paths.workspace.as_posix())}",
                f"--rootdir={paths.workspace}",
                "--import-mode=importlib",
                "-p",
                "no:cacheprovider",
                f"--basetemp={paths.scratch / 'pytest-tmp'}",
                f"--junitxml={paths.scratch / _RESULTS}",
                "--",
                *test_paths,
            ]

        result = self.backend.run(
            workspace,
            SandboxCommand(
                arguments=arguments,
                report_name=_RESULTS,
                scratch_files={_CONFIG: "[pytest]\n"},
                env={
                    "PYTHONIOENCODING": "utf-8",
                    "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                },
            ),
            self.limits,
        )
        passed, failed, skipped = self._read_counts(result.report)
        output = result.output + self._stop_reason(result)

        return TestReport(
            exit_code=result.exit_code,
            passed=passed,
            failed=failed,
            skipped=skipped,
            timed_out=result.timed_out,
            output_limited=result.output_limited,
            memory_limited=result.memory_limited,
            sandbox=self.backend.name,
            output=output[-OUTPUT_LIMIT:],
        )

    def _stop_reason(self, result: SandboxResult) -> str:
        reason = ""
        if result.timed_out:
            reason += f"\nTests stopped after {self.limits.timeout_seconds:g} seconds."
        if result.output_limited:
            reason += (
                "\nTests stopped after printing more than "
                f"{self.limits.output_bytes} bytes."
            )
        if result.memory_limited:
            reason += (
                f"\nThe tests used more than {self.limits.memory_mb} MB of memory, "
                "so a process was stopped."
            )
        return reason

    @staticmethod
    def _read_counts(report: bytes) -> tuple[int, int, int]:
        def total(name: str) -> int:
            return sum(int(suite.get(name, 0)) for suite in suites)

        try:
            suites = list(ET.fromstring(report).iter("testsuite"))
            failed = total("failures") + total("errors")
            skipped = total("skipped")
            return max(total("tests") - failed - skipped, 0), failed, skipped
        except (ET.ParseError, ValueError, LookupError):
            # pytest did not finish, or the code damaged the report, so
            # nothing counts as passed.
            return 0, 0, 0
