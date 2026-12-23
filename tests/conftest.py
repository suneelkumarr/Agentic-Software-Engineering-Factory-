import os
from unittest import mock

import pytest


@pytest.fixture
def restored_environment():
    """Undo what a test sets in os.environ, also through the code it calls."""
    with mock.patch.dict(os.environ):
        yield


@pytest.fixture(autouse=True)
def local_setup(restored_environment, monkeypatch):
    """Let tests with trusted code run without Docker or a safety service.

    tests/test_docker_sandbox.py covers the real sandbox, and
    tests/test_safety.py the safety check.
    """
    monkeypatch.setenv("SANDBOX_BACKEND", "local")
    monkeypatch.setenv("SAFETY_CHECK_ENABLED", "false")
