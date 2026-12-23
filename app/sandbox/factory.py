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
        return DockerBackend(image=image or DEFAULT_IMAGE)
    if backend == "local":
        return LocalProcessBackend()
    raise ValueError(
        f"Unknown SANDBOX_BACKEND '{backend}'; use 'docker' or 'local'"
    )
