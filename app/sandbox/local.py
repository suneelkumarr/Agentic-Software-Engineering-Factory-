import os
import shutil
import site
import stat
import sys
import tempfile
from pathlib import Path

from app.sandbox.base import (
    REPORT_BYTES,
    SandboxBackend,
    SandboxCommand,
    SandboxLimits,
    SandboxPaths,
    SandboxResult,
)
from app.sandbox.process import run_limited

# Everything else, API keys included, is withheld from generated code.
PASSED_THROUGH_ENV = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "PATHEXT")


class LocalProcessBackend(SandboxBackend):
    """Runs code in a separate process on this machine.

    This is NOT isolation: the code has the current user's file and network
    access. It gets the time and output limits, a temporary home folder and no
    inherited secrets, and works on a copy of the workspace. The CPU, memory, process and disk limits are not applied.
    """

    name = "local"

    def check_available(self) -> None:
        pass

    def run(
        self,
        workspace: Path,
        command: SandboxCommand,
        limits: SandboxLimits,
    ) -> SandboxResult:
        with tempfile.TemporaryDirectory(
            prefix="factory-tests-", ignore_cleanup_errors=True
        ) as root:
            scratch = Path(root, "scratch")
            scratch.mkdir()
            # As in a container, what the code changes is discarded.
            workspace = Path(
                shutil.copytree(workspace, Path(root, "workspace"), symlinks=True)
            )
            for name, content in command.scratch_files.items():
                (scratch / name).write_text(content, encoding="utf-8")

            outcome = run_limited(
                [
                    sys.executable,
                    *command.arguments(SandboxPaths(workspace, scratch)),
                ],
                timeout_seconds=limits.timeout_seconds,
                output_bytes=limits.output_bytes,
                cwd=workspace,
                env={**self._environment(scratch), **command.env},
            )
            report = self._read_report(scratch / command.report_name)

        return SandboxResult(
            exit_code=outcome.exit_code,
            output=outcome.stdout.decode("utf-8", errors="replace"),
            report=report,
            timed_out=outcome.timed_out,
            output_limited=outcome.output_limited,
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
        return env

    @staticmethod
    def _read_report(path: Path) -> bytes:
        try:
            # The code may have left a link, a pipe or a huge file here.
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > REPORT_BYTES:
                return b""
            return path.read_bytes()
        except OSError:
            return b""
