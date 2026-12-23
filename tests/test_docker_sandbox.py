"""Hostile and resource-hungry code against the real Docker sandbox.

Skipped without Docker and the sandbox image, unless REQUIRE_DOCKER_SANDBOX is
set, as in CI.
"""

import os
import subprocess
import textwrap
import time

import pytest

from app.sandbox import DockerBackend, SandboxLimits, SandboxUnavailableError
from app.verification import PytestRunner


@pytest.fixture(scope="module", autouse=True)
def docker():
    try:
        DockerBackend().check_available()
    except SandboxUnavailableError as exc:
        if os.environ.get("REQUIRE_DOCKER_SANDBOX"):
            raise
        pytest.skip(str(exc))


@pytest.fixture(autouse=True)
def no_container_is_left_behind():
    yield
    assert containers() == []


def containers():
    listed = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "label=software-factory-sandbox"],
        capture_output=True,
        text=True,
        check=True,
    )
    return listed.stdout.split()


def run(workspace, body, **limits):
    """Run a test function with this body in the sandbox."""
    workspace.mkdir(exist_ok=True)
    (workspace / "test_it.py").write_text(
        "import os, socket, subprocess, sys, time\n"
        "import pytest\n\n"
        "def test_it(tmp_path):\n" + textwrap.indent(textwrap.dedent(body), "    ")
    )
    settings = {"timeout_seconds": 60, **limits}
    return PytestRunner(DockerBackend(), SandboxLimits(**settings)).run(
        workspace, ["test_it.py"]
    )


def test_normal_code_works(tmp_path):
    workspace = tmp_path / "ws"
    (workspace / "pkg").mkdir(parents=True)
    (workspace / "pkg" / "__init__.py").write_text("NAME = 'é'\n", "utf-8")
    report = run(
        workspace,
        """
        import multiprocessing
        from pkg import NAME
        assert NAME == 'é'
        (tmp_path / 'a').write_text('x')
        open('in_workspace.txt', 'w').write('x')
        multiprocessing.Lock()
        assert subprocess.check_output([sys.executable, '-c', 'print(1)']) == b'1\\n'
        """,
    )

    assert report.success, report.output
    assert report.passed == 1
    assert report.sandbox == "docker"


def test_failures_are_reported(tmp_path):
    report = run(tmp_path / "ws", "assert 1 + 1 == 3")

    assert (report.exit_code, report.passed, report.failed) == (1, 0, 1)
    assert "assert (1 + 1) == 3" in report.output


@pytest.mark.parametrize(
    "body",
    [
        "with pytest.raises(OSError):\n"
        "    socket.create_connection(('1.1.1.1', 53), timeout=3)",
        "with pytest.raises(OSError):\n    socket.getaddrinfo('example.com', 80)",
        "assert [name for _, name in socket.if_nameindex() if name != 'lo'"
        " and open(f'/sys/class/net/{name}/operstate').read() == 'up\\n'] == []",
    ],
    ids=["connect", "dns", "interfaces"],
)
def test_there_is_no_network(tmp_path, body):
    assert run(tmp_path / "ws", body).success


def test_host_files_and_secrets_are_out_of_reach(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setenv("HTTP_PROXY", "http://user:password@proxy.invalid")
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "link.txt").symlink_to(secret)
    report = run(
        workspace,
        f"""
        assert not os.path.exists({str(secret)!r})
        assert not os.path.lexists('link.txt')
        assert not os.path.exists('/var/run/docker.sock')
        for environ in (os.environ, open('/proc/1/environ').read()):
            assert 'ANTHROPIC_API_KEY' not in environ
        assert not os.environ.get('HTTP_PROXY')
        """,
    )

    assert report.success, report.output


def test_code_cannot_change_the_system_or_gain_privileges(tmp_path):
    report = run(
        tmp_path / "ws",
        """
        assert os.getuid() == 65534
        for folder in ('/', '/etc', '/usr/local/bin', '/tmp', '/var/tmp'):
            with pytest.raises(OSError):
                open(os.path.join(folder, 'x'), 'w')
        with pytest.raises(OSError):
            os.setuid(0)
        status = open('/proc/self/status').read()
        assert 'CapEff:\\t0000000000000000' in status
        assert 'NoNewPrivs:\\t1' in status
        """,
    )

    assert report.success, report.output


def test_workspace_on_the_host_is_not_changed(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "keep.py").write_text("x = 1\n")
    report = run(
        workspace,
        """
        os.unlink('keep.py')
        os.symlink('/etc/passwd', 'planted')
        """,
    )

    assert report.success, report.output
    assert sorted(p.name for p in workspace.iterdir()) == ["keep.py", "test_it.py"]
    assert (workspace / "keep.py").read_text() == "x = 1\n"


def test_disk_use_is_limited(tmp_path):
    report = run(
        tmp_path / "ws",
        """
        with pytest.raises(OSError, match='No space left'):
            with open(tmp_path / 'big', 'wb') as file:
                for _ in range(100):
                    file.write(b'x' * 1_000_000)
                    file.flush()
        os.unlink(tmp_path / 'big')
        with pytest.raises(OSError, match='No space left'):
            for number in range(30_000):
                open(tmp_path / str(number), 'w').close()
        for number in range(1000):
            os.unlink(tmp_path / str(number))
        """,
        disk_mb=32,
    )

    assert report.success, report.output


def test_memory_use_is_limited(tmp_path):
    report = run(
        tmp_path / "ws", "data = b'x' * 1_000_000_000", memory_mb=128, disk_mb=32
    )

    assert report.memory_limited
    assert not report.success
    assert "more than 128 MB of memory" in report.output


def test_process_count_is_limited(tmp_path):
    report = run(
        tmp_path / "ws",
        """
        children = []
        with pytest.raises(OSError):
            for _ in range(200):
                children.append(subprocess.Popen(['sleep', '60']))
        assert len(children) < 32
        """,
        processes=32,
    )

    assert report.success, report.output


def test_output_is_limited(tmp_path):
    report = run(
        tmp_path / "ws", "while True: print('x' * 1000)", output_bytes=50_000
    )

    assert report.output_limited
    assert not report.success


def test_timeout_stops_processes_that_left_the_group(tmp_path):
    started = time.monotonic()
    report = run(
        tmp_path / "ws",
        """
        subprocess.Popen(['sleep', '300'], start_new_session=True)
        os.kill(1, 9)
        time.sleep(300)
        """,
        timeout_seconds=5,
    )

    assert report.timed_out
    assert not report.success
    assert time.monotonic() - started < 40


def test_exiting_early_does_not_count_as_passing(tmp_path):
    report = run(tmp_path / "ws", "os._exit(0)")

    assert report.exit_code == 0
    assert not report.success


def test_container_that_could_not_be_removed_is_cleaned_up_later(
    tmp_path, monkeypatch, caplog
):
    real = DockerBackend._docker

    def no_removal(self, *arguments):
        if arguments[0] == "rm":
            raise SandboxUnavailableError("daemon is busy")
        return real(self, *arguments)

    with monkeypatch.context() as patch:
        patch.setattr(DockerBackend, "_docker", no_removal)
        report = run(tmp_path / "ws", "pass")
    assert report.success, report.output
    assert "daemon is busy" in caplog.text
    assert len(containers()) == 1

    # Not expired yet, so another run could still be using it.
    DockerBackend().remove_orphans()
    assert len(containers()) == 1

    later = time.time() + 3600
    monkeypatch.setattr("app.sandbox.docker.time.time", lambda: later)
    DockerBackend().remove_orphans()
    assert containers() == []


def test_missing_image_says_how_to_build_it():
    with pytest.raises(SandboxUnavailableError, match="docker build -t no-such"):
        DockerBackend(image="no-such-image").check_available()
