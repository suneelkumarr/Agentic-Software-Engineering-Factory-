import os
from typing import Mapping

from app.sandbox.base import SandboxBackend
from app.sandbox.docker import DEFAULT_IMAGE, DockerBackend
from app.sandbox.local import LocalProcessBackend


def create_sandbox_from_env(
    environ: Mapping[str, str] = os.environ,
) -> SandboxBackend:
    """Return the backend named by SANDBOX_BACKEND, which defaults to docker.

    There is no fallback from docker to local, because that would silently
    run generated code without isolation.
    """
    backend = environ.get("SANDBOX_BACKEND", "").strip().lower() or "docker"
    if backend == "docker":
        image = environ.get("SANDBOX_IMAGE", "").strip()
        return DockerBackend(
            image=image or DEFAULT_IMAGE,
            require_user_namespace=_flag(environ, "SANDBOX_REQUIRE_USERNS"),
        )
    if backend == "local":
        return LocalProcessBackend()
    raise ValueError(
        f"Unknown SANDBOX_BACKEND '{backend}'; use 'docker' or 'local'"
    )


def _flag(environ: Mapping[str, str], name: str) -> bool:
    value = environ.get(name, "").strip().lower()
    if value in ("1", "true", "yes"):
        return True
    if value in ("", "0", "false", "no"):
        return False
    # A typo must not quietly turn a protection off.
    raise ValueError(f"{name} must be 1 or 0, not '{value}'")
