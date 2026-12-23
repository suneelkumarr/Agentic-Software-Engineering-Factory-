import pytest


@pytest.fixture(autouse=True)
def local_sandbox(monkeypatch):
    """Let tests with trusted code run without Docker.

    tests/test_docker_sandbox.py covers the real sandbox.
    """
    monkeypatch.setenv("SANDBOX_BACKEND", "local")
