import os

import pytest

from app.sandbox import (
    DockerBackend,
    LocalProcessBackend,
    SandboxCommand,
    SandboxLimits,
    SandboxUnavailableError,
    create_sandbox_from_env,
)


def test_docker_is_the_default():
    backend = create_sandbox_from_env({})

    assert isinstance(backend, DockerBackend)
    assert backend.image == "software-factory-sandbox"
    assert create_sandbox_from_env({"SANDBOX_IMAGE": "mine"}).image == "mine"


def test_running_without_isolation_must_be_chosen():
    assert isinstance(
        create_sandbox_from_env({"SANDBOX_BACKEND": "local"}),
        LocalProcessBackend,
    )
    with pytest.raises(ValueError, match="podman"):
        create_sandbox_from_env({"SANDBOX_BACKEND": "podman"})


@pytest.mark.parametrize("name", ["timeout_seconds", "memory_mb", "disk_mb"])
def test_limits_must_be_positive(name):
    with pytest.raises(ValueError, match=name):
        SandboxLimits(**{name: 0})


def test_missing_docker_is_reported(tmp_path):
    backend = DockerBackend(executable="no-such-docker")

    with pytest.raises(SandboxUnavailableError, match="not available"):
        backend.check_available()


@pytest.mark.skipif(os.name != "posix", reason="uses links and pipes")
@pytest.mark.parametrize(
    "make_report",
    [
        "os.symlink('/etc/passwd', path)",
        "os.mkfifo(path)",
        "open(path, 'wb').truncate(10_000_000)",
    ],
    ids=["link", "pipe", "huge"],
)
def test_local_backend_ignores_an_unsafe_report(tmp_path, make_report):
    command = SandboxCommand(
        arguments=lambda paths: [
            "-c",
            f"import os; path = {str(paths.scratch / 'report')!r}; {make_report}",
        ],
        report_name="report",
    )
    result = LocalProcessBackend().run(tmp_path, command, SandboxLimits())

    assert result.exit_code == 0, result.output
    assert result.report == b""
