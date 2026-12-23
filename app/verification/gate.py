from dataclasses import dataclass, field
from typing import Any, Sequence

ACCEPTANCE_TESTS = "acceptance_tests"
CODE_REVIEW = "code_review"
SECURITY_REVIEW = "security_review"
REQUIRED_CHECKS = (ACCEPTANCE_TESTS, CODE_REVIEW, SECURITY_REVIEW)


@dataclass(frozen=True)
class CheckResult:
    name: str
    # Identifies the exact code that was checked.
    code_digest: str
    # What must be fixed. The developer agent reads this, so it must not
    # contain the expected results of hidden tests.
    problems: tuple[str, ...] = ()
    # The full evidence, for people.
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return not self.problems

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "code_digest": self.code_digest,
            "problems": list(self.problems),
            "details": self.details,
        }


@dataclass(frozen=True)
class GateDecision:
    reasons: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.reasons


class QualityGate:
    """Decides, with fixed rules and no model, whether the evidence suffices.

    Every required check must have run on exactly the code being delivered and
    found nothing that must be fixed. Missing evidence counts as failure.
    """

    def __init__(self, required: Sequence[str] = REQUIRED_CHECKS):
        if not required:
            raise ValueError("The gate needs at least one required check")
        self.required = tuple(required)

    def decide(
        self, checks: Sequence[CheckResult], code_digest: str
    ) -> GateDecision:
        reasons = []
        done = {check.name for check in checks}
        for name in self.required:
            if name not in done:
                reasons.append(f"{name} did not run")
        for check in checks:
            if check.code_digest != code_digest:
                reasons.append(f"{check.name} ran on different code")
            reasons += [f"{check.name}: {problem}" for problem in check.problems]
        return GateDecision(tuple(reasons))
