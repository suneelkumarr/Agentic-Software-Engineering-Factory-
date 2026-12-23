import json
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from app.sandbox import (
    SandboxBackend,
    SandboxCommand,
    SandboxLimits,
    SandboxPaths,
    SandboxResult,
    create_sandbox_from_env,
)
from app.verification.contracts import AcceptanceCase, AcceptanceSuite

CASE_SECONDS = 15
MAX_PARALLEL = 4
OBSERVED_LIMIT = 500

_PROBE = Path(__file__).with_name("probe.py")


@dataclass(frozen=True)
class CaseResult:
    case: AcceptanceCase
    passed: bool
    # What the code did, in words.
    observed: str


@dataclass(frozen=True)
class AcceptanceReport:
    results: tuple[CaseResult, ...]
    # Name of the backend the code ran in.
    sandbox: str

    @property
    def passed(self) -> bool:
        return bool(self.results) and all(r.passed for r in self.results)

    @property
    def failures(self) -> tuple[CaseResult, ...]:
        return tuple(result for result in self.results if not result.passed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sandbox": self.sandbox,
            "cases": [
                {**asdict(r.case), "passed": r.passed, "observed": r.observed}
                for r in self.results
            ],
        }


class AcceptanceRunner:
    """Checks code against expectations that the code cannot see.

    Each case runs in a sandbox of its own, which holds that case and no other.
    The code can therefore neither look up the other cases nor affect them. It
    does see the case it is running, because it has to be called with it.

    A sandbox only reports what its expression evaluated to. The comparison
    happens here, in the trusted process, and the expected values are never
    sent. Generated code can falsify its own observation, but it cannot learn
    from the sandbox which falsification would pass.

    Easily guessed results, such as True, prove less than specific ones.
    """

    def __init__(
        self,
        backend: SandboxBackend | None = None,
        # The timeout is for one case and includes starting its sandbox.
        limits: SandboxLimits = SandboxLimits(timeout_seconds=CASE_SECONDS),
        max_parallel: int = MAX_PARALLEL,
    ):
        if max_parallel < 1:
            raise ValueError("max_parallel must be at least 1")
        self.backend = backend or create_sandbox_from_env()
        self.limits = limits
        # Without isolation, cases that run at once could find each other.
        self.max_parallel = max_parallel if self.backend.isolated else 1

    def check_available(self) -> None:
        """Raise SandboxUnavailableError when code cannot be run."""
        self.backend.check_available()

    def run(self, workspace: Path, suite: AcceptanceSuite) -> AcceptanceReport:
        with ThreadPoolExecutor(self.max_parallel) as pool:
            results = tuple(
                pool.map(lambda case: self._run_case(workspace, case), suite.cases)
            )
        return AcceptanceReport(results, sandbox=self.backend.name)

    def _run_case(self, workspace: Path, case: AcceptanceCase) -> CaseResult:
        def arguments(paths: SandboxPaths) -> list[str]:
            return [
                "-B",
                "-P",
                str(paths.scratch / _PROBE.name),
                str(paths.scratch),
                str(paths.workspace),
            ]

        # Built field by field, so that nothing else about the case leaks.
        visible = {"setup": case.setup, "expression": case.expression}
        result = self.backend.run(
            workspace,
            SandboxCommand(
                arguments=arguments,
                report_name="observation.json",
                scratch_files={
                    _PROBE.name: _PROBE.read_text("utf-8"),
                    "case.json": json.dumps(visible),
                },
                env={"PYTHONIOENCODING": "utf-8"},
            ),
            self.limits,
        )
        return CaseResult(
            case, *_judge(case, _read_observation(result), _missing_reason(result))
        )


def _read_observation(result: SandboxResult) -> Any:
    # A process that did not end normally is not believed.
    if result.exit_code != 0 or result.memory_limited:
        return None
    try:
        return json.loads(result.report)
    except (ValueError, RecursionError):
        return None


def _missing_reason(result: SandboxResult) -> str:
    if result.timed_out:
        return "nothing: the case ran too long"
    if result.output_limited:
        return "nothing: the code printed too much"
    if result.memory_limited:
        return "nothing: the code used too much memory"
    return "nothing: the process ended early"


def _judge(
    case: AcceptanceCase, observation: Any, nothing: str
) -> tuple[bool, str]:
    if not isinstance(observation, dict):
        return False, nothing
    if "value" in observation:
        value = observation["value"]
        passed = not case.raises and _same(case.expected, value)
        return passed, _short(f"returned {json.dumps(value)}")
    if "raised" in observation:
        names = observation["raised"]
        passed = (
            bool(case.raises) and isinstance(names, list) and case.raises in names
        )
        return passed, _short(f"raised {observation.get('message')}")
    if "setup_error" in observation:
        return False, _short(f"setup failed with {observation['setup_error']}")
    if "unusable" in observation:
        return False, _short(
            f"returned a {observation['unusable']}, which is not a JSON value"
        )
    return False, nothing


def _short(text: str) -> str:
    return text if len(text) <= OBSERVED_LIMIT else text[:OBSERVED_LIMIT] + "..."


def _same(expected: Any, actual: Any) -> bool:
    """Compare JSON values. Unlike ==, True is not 1, and floats may round."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if isinstance(expected, int) and isinstance(actual, int):
            return expected == actual
        try:
            return math.isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-12)
        except OverflowError:
            return False
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(
            map(_same, expected, actual)
        )
    if isinstance(expected, dict) and isinstance(actual, dict):
        return expected.keys() == actual.keys() and all(
            _same(value, actual[key]) for key, value in expected.items()
        )
    return type(expected) is type(actual) and expected == actual
