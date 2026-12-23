import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, fields
from pathlib import Path, PurePath
from typing import Callable, Mapping, Sequence

# A larger report is dropped, which counts as no report.
REPORT_BYTES = 5_000_000


class SandboxError(Exception):
    """Base class for sandbox failures."""


class SandboxUnavailableError(SandboxError):
    """The sandbox cannot run code until someone fixes its setup."""


# Smallest and largest accepted value of each limit. The largest ones only
# catch mistakes, such as bytes given as megabytes.
_RANGES: dict[str, tuple[float, float]] = {
    "timeout_seconds": (0.1, 86_400),
    "output_bytes": (1, 100_000_000),
    "memory_mb": (16, 1_048_576),
    "cpus": (0.01, 1024),
    "processes": (1, 100_000),
    "disk_mb": (1, 1_048_576),
}


@dataclass(frozen=True)
class SandboxLimits:
    timeout_seconds: float = 120.0
    output_bytes: int = 1_000_000
    memory_mb: int = 512
    cpus: float = 1.0
    processes: int = 128
    # Held in memory by the Docker backend, so it counts towards memory_mb.
    disk_mb: int = 128

    def __post_init__(self) -> None:
        for limit in fields(self):
            value = getattr(self, limit.name)
            accepted = (int, float) if limit.type is float else (int,)
            # bool is a kind of int in Python.
            if isinstance(value, bool) or not isinstance(value, accepted):
                kind = "a number" if limit.type is float else "a whole number"
                raise TypeError(f"{limit.name} must be {kind}, not {value!r}")
            low, high = _RANGES[limit.name]
            if not math.isfinite(value) or not low <= value <= high:
                raise ValueError(
                    f"{limit.name} must be between {low} and {high}, not {value!r}"
                )


@dataclass(frozen=True)
class SandboxPaths:
    """Where things are, as the sandboxed code sees them."""

    workspace: PurePath
    # Temporary folder outside the workspace.
    scratch: PurePath


@dataclass(frozen=True)
class SandboxCommand:
    """A Python command line. It runs with the workspace as its directory."""

    # Builds the arguments for the Python interpreter.
    arguments: Callable[[SandboxPaths], Sequence[str]]
    # Name of the file in the scratch folder to hand back.
    report_name: str
    # Text files to put in the scratch folder first, by name.
    scratch_files: Mapping[str, str] = field(default_factory=dict)
    env: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SandboxResult:
    # None when the code was stopped for exceeding a time or output limit.
    exit_code: int | None
    output: str
    # Written by the untrusted code. Empty when there is none.
    report: bytes
    timed_out: bool = False
    output_limited: bool = False
    memory_limited: bool = False


class SandboxBackend(ABC):
    """Runs generated code. Each implementation says what it protects."""

    # Recorded with the test results.
    name: str
    # Whether code is kept away from this machine and from other runs.
    isolated: bool = False

    @abstractmethod
    def check_available(self) -> None:
        """Raise SandboxUnavailableError when code cannot be run."""

    @abstractmethod
    def run(
        self,
        workspace: Path,
        command: SandboxCommand,
        limits: SandboxLimits,
    ) -> SandboxResult:
        """Run the command and leave none of its processes behind."""
