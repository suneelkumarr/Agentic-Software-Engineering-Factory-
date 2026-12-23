import json
import os
import subprocess
import time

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


def test_requiring_user_namespaces_can_be_set():
    def required(value):
        environ = {"SANDBOX_REQUIRE_USERNS": value}
        return create_sandbox_from_env(environ).require_user_namespace

    assert required("1") is required("TRUE") is True
    assert required("") is required("0") is False
    with pytest.raises(ValueError, match="SANDBOX_REQUIRE_USERNS"):
        required("ture")


LIMITS = [
    "timeout_seconds",
    "output_bytes",
    "memory_mb",
    "cpus",
    "processes",
    "disk_mb",
]


@pytest.mark.parametrize("name", LIMITS)
@pytest.mark.parametrize("value", [0, -1, 10**12])
def test_limits_must_be_in_range(name, value):
    with pytest.raises(ValueError, match=name):
        SandboxLimits(**{name: value})


@pytest.mark.parametrize("name", ["timeout_seconds", "cpus"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_limits_must_be_finite(name, value):
    with pytest.raises(ValueError, match=name):
        SandboxLimits(**{name: value})


@pytest.mark.parametrize("name", LIMITS)
@pytest.mark.parametrize("value", [True, "5", None])
def test_limits_must_be_numbers(name, value):
    with pytest.raises(TypeError, match=name):
        SandboxLimits(**{name: value})


@pytest.mark.parametrize("name", ["output_bytes", "memory_mb", "processes", "disk_mb"])
def test_counted_limits_must_be_whole_numbers(name):
    with pytest.raises(TypeError, match=name):
        SandboxLimits(**{name: 64.0})


def test_time_and_cpus_accept_any_number():
    limits = SandboxLimits(timeout_seconds=2, cpus=0.5)

    assert (limits.timeout_seconds, limits.cpus) == (2, 0.5)


class ScriptedDocker(DockerBackend):
    """Answers docker commands from a dict, by their first word.

    A string answers with that output, and an exception is raised.
    """

    def __init__(self, answers=None, security=(), system="Linux", **kwargs):
        super().__init__(**kwargs)
        info = {"SecurityOptions": list(security), "OperatingSystem": system}
        self.answers = {"info": json.dumps(info), **(answers or {})}
        self.calls = []

    def _docker(self, *arguments):
        self.calls.append(arguments)
        answer = self.answers.get(arguments[0], "")
        if isinstance(answer, Exception):
            raise answer
        code, stderr = (1, answer[1]) if isinstance(answer, tuple) else (0, "")
        stdout = "" if code else answer
        return subprocess.CompletedProcess(arguments, code, stdout, stderr)


COMMAND = SandboxCommand(arguments=lambda paths: ["-V"], report_name="report")


@pytest.mark.parametrize(
    "removal",
    [SandboxUnavailableError("daemon went away"), ("failed", "daemon went away")],
    ids=["raises", "fails"],
)
def test_cleanup_failure_does_not_hide_the_original_error(
    tmp_path, caplog, removal
):
    backend = ScriptedDocker(
        {"create": ("failed", "bad option"), "rm": removal}
    )

    with pytest.raises(SandboxUnavailableError, match="bad option"):
        backend.run(tmp_path, COMMAND, SandboxLimits())
    assert "Could not remove sandbox" in caplog.text
    assert "daemon went away" in caplog.text


def test_only_expired_containers_are_orphans(caplog):
    now = int(time.time())
    backend = ScriptedDocker({"ps": f"old {now - 5}\nrunning {now + 60}\nodd \n"})
    backend.remove_orphans()

    removed = [call[-1] for call in backend.calls if call[0] == "rm"]
    assert removed == ["old"]


@pytest.mark.parametrize(
    "listing", [SandboxUnavailableError("slow"), ("failed", "slow")]
)
def test_failure_to_list_orphans_is_only_logged(caplog, listing):
    ScriptedDocker({"ps": listing}).remove_orphans()

    assert "Could not look for orphaned sandboxes: slow" in caplog.text


def test_docker_with_root_is_warned_about_once(caplog):
    backend = ScriptedDocker(security=["name=seccomp,profile=builtin"])
    backend.check_available()
    backend.check_available()

    assert caplog.text.count("without user namespaces") == 1


def test_docker_with_root_can_be_refused():
    backend = ScriptedDocker(require_user_namespace=True)

    with pytest.raises(SandboxUnavailableError, match="user namespaces"):
        backend.check_available()


@pytest.mark.parametrize("option", ["name=rootless", "name=userns"])
def test_user_namespaces_are_accepted(caplog, option):
    ScriptedDocker(
        security=["name=seccomp,profile=builtin", option],
        require_user_namespace=True,
    ).check_available()

    assert caplog.text == ""


def test_docker_desktop_is_not_warned_about(caplog):
    ScriptedDocker(system="Docker Desktop").check_available()

    assert caplog.text == ""


@pytest.mark.parametrize(
    "info", [("failed", "cannot connect"), '{"ServerErrors": ["cannot connect"]}']
)
def test_stopped_daemon_is_reported(info):
    with pytest.raises(SandboxUnavailableError, match="cannot connect"):
        ScriptedDocker({"info": info}).check_available()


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
