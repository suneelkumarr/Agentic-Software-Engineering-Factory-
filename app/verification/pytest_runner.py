import os
import shlex
import signal
import site
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

# Everything else, API keys included, is withheld from generated code.
PASSED_THROUGH_ENV = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "PATHEXT")

OUTPUT_LIMIT = 6000


@dataclass(frozen=True)
class TestReport:
    # Tells pytest that this is not a test class.
    __test__ = False

    exit_code: int | None
    passed: int
    failed: int
    skipped: int
    timed_out: bool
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

    The process gets a time limit, a temporary home folder and no inherited
    secrets. It is NOT a sandbox: the code still runs as the current user, with
    that user's file and network access.
    """

    def __init__(self, timeout_seconds: float = 120.0):
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.timeout_seconds = timeout_seconds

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
            log = scratch / "output.log"

            command = [
                sys.executable,
                "-B",
                "-P",
                "-m",
                "pytest",
                "-q",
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
            exit_code = self._execute(
                command, workspace, self._environment(scratch), log
            )
            output = log.read_text(encoding="utf-8", errors="replace")
            passed, failed, skipped = self._read_counts(results)

        timed_out = exit_code is None
        if timed_out:
            output += f"\nTests stopped after {self.timeout_seconds:g} seconds."

        return TestReport(
            exit_code=exit_code,
            passed=passed,
            failed=failed,
            skipped=skipped,
            timed_out=timed_out,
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

    def _execute(
        self,
        command: list[str],
        workspace: Path,
        env: dict[str, str],
        log: Path,
    ) -> int | None:
        """Return the exit code, or None when the time limit was reached."""
        with log.open("wb") as log_file:
            process = subprocess.Popen(
                command,
                cwd=workspace,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                return process.wait(timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired:
                return None
            finally:
                self._kill(process)

    @staticmethod
    def _kill(process: subprocess.Popen) -> None:
        """Stop the test process and anything it left running."""
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        elif process.poll() is None:
            process.kill()
        process.wait()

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
