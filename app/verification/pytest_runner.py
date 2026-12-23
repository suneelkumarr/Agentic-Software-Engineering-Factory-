import os
import shlex
import site
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from app.sandbox.process import run_limited

# Everything else, API keys included, is withheld from generated code.
PASSED_THROUGH_ENV = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "PATHEXT")

# How much of the end of the output is kept in the report.
OUTPUT_LIMIT = 6000
# The tests are stopped when they print more than this.
MAX_OUTPUT_BYTES = 1_000_000


@dataclass(frozen=True)
class TestReport:
    # Tells pytest that this is not a test class.
    __test__ = False

    exit_code: int | None
    passed: int
    failed: int
    skipped: int
    timed_out: bool
    output_limited: bool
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
    """Runs a workspace's tests in a separate process.

    The process gets a time limit, an output limit, a temporary home folder and
    no inherited secrets. It is NOT a sandbox: the code still runs as the current user, with
    that user's file and network access.
    """

    def __init__(
        self,
        timeout_seconds: float = 120.0,
        max_output_bytes: int = MAX_OUTPUT_BYTES,
    ):
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be positive")
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes

    def run(self, workspace: Path, test_paths: Sequence[str]) -> TestReport:
        if not test_paths:
            raise ValueError("test_paths cannot be empty")

        with tempfile.TemporaryDirectory(
            prefix="factory-tests-", ignore_cleanup_errors=True
        ) as scratch_name:
            # Kept outside the workspace, so generated files cannot replace it.
            scratch = Path(scratch_name)
            config = scratch / "pytest.ini"
            config.write_text(
                "[pytest]\n"
                f"pythonpath = {shlex.quote(workspace.as_posix())}\n",
                encoding="utf-8",
            )
            results = scratch / "results.xml"

            command = [
                sys.executable,
                "-B",
                "-P",
                "-m",
                "pytest",
                "-q",
                # pytest would otherwise save what tests print in a temporary
                # file, where the output limit cannot see it.
                "--capture=no",
                "-c",
                str(config),
                f"--rootdir={workspace}",
                "--import-mode=importlib",
                "-p",
                "no:cacheprovider",
                f"--basetemp={scratch / 'pytest-tmp'}",
                f"--junitxml={results}",
                "--",
                *test_paths,
            ]
            outcome = run_limited(
                command,
                timeout_seconds=self.timeout_seconds,
                output_bytes=self.max_output_bytes,
                cwd=workspace,
                env=self._environment(scratch),
            )
            passed, failed, skipped = self._read_counts(results)

        output = outcome.stdout.decode("utf-8", errors="replace")
        if outcome.timed_out:
            output += f"\nTests stopped after {self.timeout_seconds:g} seconds."
        if outcome.output_limited:
            output += (
                "\nTests stopped after printing more than "
                f"{self.max_output_bytes} bytes."
            )

        return TestReport(
            exit_code=outcome.exit_code,
            passed=passed,
            failed=failed,
            skipped=skipped,
            timed_out=outcome.timed_out,
            output_limited=outcome.output_limited,
            output=output[-OUTPUT_LIMIT:],
        )

    @staticmethod
    def _environment(scratch: Path) -> dict[str, str]:
        env = {
            name: os.environ[name]
            for name in PASSED_THROUGH_ENV
            if name in os.environ
        }
        for name in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP"):
            env[name] = str(scratch)
        # Changing HOME would otherwise hide a pytest installed with --user.
        env["PYTHONUSERBASE"] = site.getuserbase()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
        return env

    @staticmethod
    def _read_counts(results: Path) -> tuple[int, int, int]:
        try:
            suites = list(ET.parse(results).getroot().iter("testsuite"))
        except (OSError, ET.ParseError):
            # pytest did not finish, so nothing counts as passed.
            return 0, 0, 0

        def total(name: str) -> int:
            return sum(int(suite.get(name, 0)) for suite in suites)

        failed = total("failures") + total("errors")
        skipped = total("skipped")
        return max(total("tests") - failed - skipped, 0), failed, skipped
