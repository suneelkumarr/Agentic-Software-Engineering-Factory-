import json
import math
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

CASE_SECONDS = 10
OBSERVED_LIMIT = 500

_PROBE = Path(__file__).with_name("probe.py")
_REPORT = "observations.json"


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

    The sandbox only reports what each expression evaluated to. The comparison
    happens here, in the trusted process, and the expected values are never
    sent. Generated code can falsify its own observations, but it cannot learn
    from the sandbox which falsification would pass.

    Easily guessed results, such as True, prove less than specific ones.
    """

    def __init__(
        self,
        backend: SandboxBackend | None = None,
        limits: SandboxLimits = SandboxLimits(),
        case_seconds: float = CASE_SECONDS,
    ):
        self.backend = backend or create_sandbox_from_env()
        self.limits = limits
        self.case_seconds = case_seconds

    def check_available(self) -> None:
        """Raise SandboxUnavailableError when code cannot be run."""
        self.backend.check_available()

    def run(self, workspace: Path, suite: AcceptanceSuite) -> AcceptanceReport:
        def arguments(paths: SandboxPaths) -> list[str]:
            return [
                "-B",
                "-P",
                str(paths.scratch / _PROBE.name),
                str(paths.scratch),
                str(paths.workspace),
                f"{self.case_seconds:g}",
            ]

        # Built field by field, so that nothing else about a case leaks.
        visible = [
            {"setup": case.setup, "expression": case.expression}
            for case in suite.cases
        ]
        result = self.backend.run(
            workspace,
            SandboxCommand(
                arguments=arguments,
                report_name=_REPORT,
                scratch_files={
                    _PROBE.name: _PROBE.read_text("utf-8"),
                    "cases.json": json.dumps(visible),
                },
                env={"PYTHONIOENCODING": "utf-8"},
            ),
            self.limits,
        )
        observations = _read_observations(result)
        nothing = _missing_reason(result)
        return AcceptanceReport(
            results=tuple(
                CaseResult(case, *_judge(case, observations.get(str(n)), nothing))
                for n, case in enumerate(suite.cases)
            ),
            sandbox=self.backend.name,
        )


def _read_observations(result: SandboxResult) -> dict[str, Any]:
    try:
        data = json.loads(result.report)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _missing_reason(result: SandboxResult) -> str:
    if result.timed_out:
        return "nothing: the cases together exceeded the time limit"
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
    if "timed_out" in observation:
        return False, "nothing: the case ran too long"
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
