import io
import json
import logging
import subprocess
import tarfile
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath
from typing import IO, Any

from app.sandbox.base import (
    REPORT_BYTES,
    SandboxBackend,
    SandboxCommand,
    SandboxLimits,
    SandboxPaths,
    SandboxResult,
    SandboxUnavailableError,
)
from app.sandbox.process import run_limited

logger = logging.getLogger(__name__)

DEFAULT_IMAGE = "software-factory-sandbox"

_LABEL = "software-factory-sandbox"
# When a container is certainly no longer in use, in seconds since 1970.
_EXPIRY_LABEL = f"{_LABEL}.expires"
_ROOT = PurePosixPath("/sandbox")
_PATHS = SandboxPaths(_ROOT / "workspace", _ROOT / "scratch")
_NOBODY = "65534:65534"
_CONTROL_TIMEOUT_SECONDS = 60
# How long the code may outlive its time limit when nobody stops it.
_GRACE_SECONDS = 30
# Time for the Docker commands around a run, on top of the run itself.
_EXPIRY_MARGIN_SECONDS = 600
# Docker copies these from the user's config, and they can hold a password.
_PROXY_VARIABLES = ("http_proxy", "https_proxy", "ftp_proxy", "no_proxy", "all_proxy")

# Unpacks the files from stdin, runs Python and returns the report on stderr,
# which the code itself is not given. As process 1 the shell cannot be killed
# from inside the container. `timeout` matters only when the factory process
# dies before it can remove the container.
_SCRIPT = """\
exec 3>&2 2>&1
tar -x -C /sandbox || exit 1
cd /sandbox/workspace || exit 1
limit=$1 report=$2
shift 2
timeout -s KILL "$limit" python "$@" </dev/null 3>&-
code=$?
[ -f "$report" ] && cat "$report" >&3
exit "$code"
"""


class DockerBackend(SandboxBackend):
    """Runs code in a throwaway container.

    The container has no network, no capabilities, a read-only system and an
    unprivileged user. Nothing on this machine is mounted: the code works on
    a copy of the workspace held in memory, and its changes are discarded.

    It shares the host's kernel, so a kernel or Docker vulnerability could
    still let code out. With user namespaces, as in rootless Docker, such code
    does not become root on the host. require_user_namespace refuses to run
    without them.
    """

    name = "docker"
    isolated = True

    def __init__(
        self,
        image: str = DEFAULT_IMAGE,
        executable: str = "docker",
        require_user_namespace: bool = False,
    ):
        self.image = image
        self.require_user_namespace = require_user_namespace
        self._executable = executable
        self._warned = False

    def check_available(self) -> None:
        self._check_daemon()
        result = self._docker("image", "inspect", "--format", "{{.Id}}", self.image)
        if result.returncode == 0:
            return
        error = result.stderr.strip()
        if "no such image" in error.lower():
            raise SandboxUnavailableError(
                f"The sandbox image '{self.image}' does not exist. Build it with: "
                f"docker build -t {self.image} app/sandbox/image"
            )
        raise SandboxUnavailableError(f"Docker is not available. {error}")

    def _check_daemon(self) -> None:
        result = self._docker("info", "--format", "{{json .}}")
        try:
            info = json.loads(result.stdout)
        except ValueError:
            info = {}
        # When the daemon is down, some versions exit with 0 and list errors.
        errors = info.get("ServerErrors") or []
        if result.returncode != 0 or errors or not info:
            detail = " ".join(errors) or result.stderr.strip()
            raise SandboxUnavailableError(f"Docker is not available. {detail}")

        options = {
            option.split(",")[0] for option in info.get("SecurityOptions") or []
        }
        if options & {"name=rootless", "name=userns"}:
            return
        problem = (
            "Docker runs without user namespaces, so code that escapes a "
            "container would be root on its host. Use rootless Docker: "
            "https://docs.docker.com/engine/security/rootless/"
        )
        if self.require_user_namespace:
            raise SandboxUnavailableError(problem)
        # Docker Desktop's host is a virtual machine, not the user's computer.
        if not self._warned and info.get("OperatingSystem") != "Docker Desktop":
            self._warned = True
            logger.warning(problem)

    def remove_orphans(self) -> None:
        """Remove containers that an earlier run could not remove.

        Every run starts with this. Only containers past their expiry are
        touched, so it is safe while other factories share the daemon. Failures
        are logged, because they do not affect the next container.
        """
        try:
            listed = self._docker(
                "ps",
                "--all",
                f"--filter=label={_EXPIRY_LABEL}",
                f'--format={{{{.ID}}}} {{{{.Label "{_EXPIRY_LABEL}"}}}}',
            )
        except SandboxUnavailableError as exc:
            logger.warning("Could not look for orphaned sandboxes: %s", exc)
            return
        if listed.returncode != 0:
            logger.warning(
                "Could not look for orphaned sandboxes: %s", listed.stderr.strip()
            )
            return
        for line in listed.stdout.splitlines():
            container, _, expires = line.partition(" ")
            if expires.isdecimal() and int(expires) < time.time():
                logger.warning("Removing orphaned sandbox %s", container)
                self._remove(container)

    def _remove(self, container: str) -> None:
        """Remove a container and every process in it. Never raises.

        An error here would hide the result or error of the run. A container
        that stays is removed by a later run.
        """
        try:
            result = self._docker("rm", "--force", "--volumes", container)
        except SandboxUnavailableError as exc:
            error = str(exc)
        else:
            error = result.stderr.strip()
            if result.returncode == 0 or "no such container" in error.lower():
                return
        logger.error("Could not remove sandbox %s: %s", container, error)

    def run(
        self,
        workspace: Path,
        command: SandboxCommand,
        limits: SandboxLimits,
    ) -> SandboxResult:
        self.check_available()
        self.remove_orphans()
        name = f"factory-sandbox-{uuid.uuid4().hex}"
        try:
            created = self._docker(*self._create_arguments(name, command, limits))
            if created.returncode != 0:
                raise SandboxUnavailableError(
                    f"The sandbox could not be created. {created.stderr.strip()}"
                )
            # Docker only warns when the machine cannot enforce a limit.
            if "discarded" in created.stderr.lower():
                raise SandboxUnavailableError(
                    "Docker cannot enforce the sandbox limits. "
                    f"{created.stderr.strip()}"
                )

            with tempfile.TemporaryFile() as files:
                self._pack(files, workspace, command)
                files.seek(0)
                outcome = run_limited(
                    [self._executable, "start", "--attach", "--interactive", name],
                    timeout_seconds=limits.timeout_seconds,
                    output_bytes=limits.output_bytes,
                    stderr_bytes=REPORT_BYTES,
                    stdin=files,
                )

            stopped = outcome.timed_out or outcome.output_limited
            state = self._state(name)
            if not stopped and (state["Error"] or state["Status"] != "exited"):
                detail = state["Error"] or outcome.stderr.decode(errors="replace")
                raise SandboxUnavailableError(
                    f"The sandbox could not run. {detail.strip()}"
                )
            return SandboxResult(
                exit_code=None if stopped else state["ExitCode"],
                output=outcome.stdout.decode("utf-8", errors="replace"),
                report=b"" if stopped else outcome.stderr,
                timed_out=outcome.timed_out,
                output_limited=outcome.output_limited,
                memory_limited=state["OOMKilled"],
            )
        finally:
            self._remove(name)

    def _create_arguments(
        self, name: str, command: SandboxCommand, limits: SandboxLimits
    ) -> list[str]:
        scratch = str(_PATHS.scratch)
        lifetime = limits.timeout_seconds + _GRACE_SECONDS
        expires = int(time.time() + lifetime + _EXPIRY_MARGIN_SECONDS)
        env = {
            **{proxy: "" for proxy in _PROXY_VARIABLES},
            **{proxy.upper(): "" for proxy in _PROXY_VARIABLES},
            "HOME": scratch,
            "TMPDIR": scratch,
            **command.env,
        }
        return [
            "create",
            f"--name={name}",
            f"--label={_LABEL}",
            f"--label={_EXPIRY_LABEL}={expires}",
            "--pull=never",
            "--interactive",
            "--network=none",
            "--read-only",
            f"--user={_NOBODY}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--cpus={limits.cpus:g}",
            f"--memory={limits.memory_mb}m",
            # The same as --memory, which means no swap.
            f"--memory-swap={limits.memory_mb}m",
            f"--pids-limit={limits.processes}",
            "--ulimit=core=0",
            # The only writable places. The inode limit stops floods of empty
            # files, which take no space.
            f"--tmpfs={_ROOT}:rw,nosuid,nodev,mode=1777,"
            f"size={limits.disk_mb}m,nr_inodes=20000",
            "--shm-size=16m",
            # Docker would otherwise save all output on this machine's disk.
            "--log-driver=none",
            *(f"--env={key}={value}" for key, value in env.items()),
            "--entrypoint=/bin/sh",
            self.image,
            "-c",
            _SCRIPT,
            "sandbox",
            f"{lifetime:.3f}",
            str(_PATHS.scratch / command.report_name),
            *command.arguments(_PATHS),
        ]

    @staticmethod
    def _pack(target: IO[bytes], workspace: Path, command: SandboxCommand) -> None:
        def plain(entry: tarfile.TarInfo) -> tarfile.TarInfo | None:
            # Links and devices are left out, so nothing outside is copied.
            if not (entry.isfile() or entry.isdir()):
                return None
            entry.mode = 0o755 if entry.isdir() else 0o644
            entry.uid = entry.gid = 0
            entry.uname = entry.gname = ""
            return entry

        with tarfile.open(fileobj=target, mode="w") as archive:
            archive.add(workspace, "workspace", filter=plain)
            folder = tarfile.TarInfo("scratch")
            folder.type = tarfile.DIRTYPE
            folder.mode = 0o755
            archive.addfile(folder)
            for name, content in command.scratch_files.items():
                data = content.encode("utf-8")
                entry = tarfile.TarInfo(f"scratch/{name}")
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))

    def _state(self, name: str) -> dict[str, Any]:
        result = self._docker("container", "inspect", "--format", "{{json .State}}", name)
        if result.returncode != 0:
            raise SandboxUnavailableError(
                f"The sandbox disappeared. {result.stderr.strip()}"
            )
        return json.loads(result.stdout)

    def _docker(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                [self._executable, *arguments],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=_CONTROL_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SandboxUnavailableError(f"Docker is not available. {exc}") from exc
