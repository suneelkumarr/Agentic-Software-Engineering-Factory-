import pytest


@pytest.fixture(autouse=True)
def local_setup(monkeypatch):
    """Let tests with trusted code run without Docker or a safety service.

    tests/test_docker_sandbox.py covers the real sandbox, and
    tests/test_safety.py the safety check.
    """
    monkeypatch.setenv("SANDBOX_BACKEND", "local")
    monkeypatch.setenv("SAFETY_CHECK_ENABLED", "false")
