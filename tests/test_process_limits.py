import sys
import time

import pytest

from app.sandbox import LocalProcessBackend, SandboxLimits
from app.sandbox.process import run_limited
from app.verification import PytestRunner

FLOOD = "while True:\n    print('x' * 1000)\n"


def run(code, **kwargs):
    limits = {"timeout_seconds": 30, "output_bytes": 10_000, **kwargs}
    return run_limited([sys.executable, "-c", code], **limits)


def test_output_within_the_limit_is_kept():
    outcome = run(
        "import sys; print('out', flush=True); print('err', file=sys.stderr);"
        "sys.exit(3)"
    )

    assert outcome.exit_code == 3
    assert outcome.stdout.split() == [b"out", b"err"]
    assert not outcome.timed_out and not outcome.output_limited


def test_output_exactly_at_the_limit_is_allowed():
    outcome = run("print('x' * 100, end='')", output_bytes=100)

    assert outcome.exit_code == 0
    assert outcome.stdout == b"x" * 100


@pytest.mark.parametrize("code", [FLOOD, "print('x' * 10_001)"])
def test_too_much_output_stops_the_process(code):
    outcome = run(code)

    assert outcome.output_limited
    assert outcome.exit_code is None
    assert len(outcome.stdout) == 10_000


def test_stderr_can_have_its_own_limit():
    outcome = run(
        "import sys; print('out'); sys.stderr.write('e' * 100)",
        stderr_bytes=10,
    )

    assert outcome.output_limited
    assert outcome.stderr == b"e" * 10


@pytest.mark.parametrize("parent_ends", [True, False], ids=["exits", "hangs"])
def test_child_processes_are_stopped(tmp_path, parent_ends):
    beat = tmp_path / "beat"
    child = (
        "import time\n"
        "while True:\n"
        f"    open({str(beat)!r}, 'a').write('x')\n"
        "    time.sleep(0.05)\n"
    )
    outcome = run(
        "import os, subprocess, sys, time\n"
        f"subprocess.Popen([sys.executable, '-c', {child!r}])\n"
        f"while not os.path.exists({str(beat)!r}): time.sleep(0.05)\n"
        f"time.sleep({0 if parent_ends else 60})\n",
        timeout_seconds=30 if parent_ends else 3,
    )

    assert outcome.timed_out is not parent_ends
    size = beat.stat().st_size
    time.sleep(0.5)
    assert beat.stat().st_size == size


@pytest.mark.parametrize(
    "body",
    [
        "while True: print('x' * 1000)",
        "while True: os.write(1, b'x' * 1000)",
        "subprocess.run([sys.executable, '-c', \"while True: print('x' * 99)\"])",
    ],
    ids=["print", "file descriptor", "child process"],
)
def test_runner_stops_tests_that_print_too_much(tmp_path, body):
    (tmp_path / "test_flood.py").write_text(
        f"import os, subprocess, sys\n\ndef test_flood():\n    {body}\n"
    )
    report = PytestRunner(
        LocalProcessBackend(), SandboxLimits(output_bytes=50_000)
    ).run(
        tmp_path, ["test_flood.py"]
    )

    assert report.output_limited is True
    assert report.success is False
    assert "printing more than 50000 bytes" in report.output
