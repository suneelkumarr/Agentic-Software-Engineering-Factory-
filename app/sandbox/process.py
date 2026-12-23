"""Runs a process with limits on its time and output, and stops its children."""

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Mapping, Sequence

if os.name == "nt":
    from app.sandbox.windows_job import JobObject

_POLL_SECONDS = 0.05
_CHUNK_BYTES = 65536
# How long to wait for the last output once the process has been stopped.
_DRAIN_SECONDS = 5.0


@dataclass(frozen=True)
class ProcessOutcome:
    # None when the process was stopped for exceeding a limit.
    exit_code: int | None
    stdout: bytes
    # Empty when stderr was merged into stdout.
    stderr: bytes
    timed_out: bool
    output_limited: bool


class _Collector(threading.Thread):
    """Reads a pipe into memory and never keeps more than its limit."""

    def __init__(self, pipe: IO[bytes], limit: int, exceeded: threading.Event):
        super().__init__(daemon=True)
        self._pipe = pipe
        self._limit = limit
        self._exceeded = exceeded
        self._data = bytearray()

    def run(self) -> None:
        # Closing the pipe at the limit also stops a writer that got away.
        with self._pipe:
            while chunk := self._pipe.read1(_CHUNK_BYTES):
                room = self._limit - len(self._data)
                self._data += chunk[:room]
                if len(chunk) > room:
                    self._exceeded.set()
                    return

    @property
    def data(self) -> bytes:
        return bytes(self._data)


def run_limited(
    command: Sequence[str],
    *,
    timeout_seconds: float,
    output_bytes: int,
    stderr_bytes: int | None = None,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    stdin: IO[bytes] | int = subprocess.DEVNULL,
) -> ProcessOutcome:
    """Run a command and stop its process tree when it ends or hits a limit.

    stderr is merged into stdout, unless stderr_bytes gives it its own limit.
    """
    process = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if stderr_bytes is None else subprocess.PIPE,
        # On Windows the process starts suspended, so that it cannot start a
        # child before it belongs to the job.
        **(
            {"creationflags": JobObject.CREATE_SUSPENDED}
            if os.name == "nt"
            else {"start_new_session": True}
        ),
    )
    exceeded = threading.Event()
    timed_out = False
    collectors = []
    job = None
    try:
        if os.name == "nt":
            job = JobObject()
            job.adopt_and_resume(process)

        collectors.append(_Collector(process.stdout, output_bytes, exceeded))
        if stderr_bytes is not None:
            collectors.append(_Collector(process.stderr, stderr_bytes, exceeded))
        for collector in collectors:
            collector.start()

        deadline = time.monotonic() + timeout_seconds
        while process.poll() is None and not exceeded.wait(_POLL_SECONDS):
            if time.monotonic() >= deadline:
                timed_out = True
                break
    finally:
        _stop_tree(process, job)

    for collector in collectors:
        collector.join(_DRAIN_SECONDS)

    output_limited = exceeded.is_set()
    return ProcessOutcome(
        exit_code=None if timed_out or output_limited else process.returncode,
        stdout=collectors[0].data,
        stderr=collectors[1].data if stderr_bytes is not None else b"",
        timed_out=timed_out,
        output_limited=output_limited,
    )


def _stop_tree(process: subprocess.Popen, job: "JobObject | None") -> None:
    """Stop the process and anything it left running."""
    if job is not None:
        job.close()
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    elif process.poll() is None:
        process.kill()
    process.wait()
