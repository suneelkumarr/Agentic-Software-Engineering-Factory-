"""What the verification agents hand to each other, checked before use.

Every parse() takes the decoded JSON answer of a model. Its error messages are
written to be sent back to that model.
"""

import ast
import json
from dataclasses import asdict, dataclass
from typing import Any

MAX_CRITERIA = 20
MAX_CASES = 60
SEVERITIES = ("critical", "high", "medium", "low")
BLOCKING_SEVERITIES = frozenset({"critical", "high"})


class InvalidAnswerError(ValueError):
    """The answer breaks a rule of its contract."""


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _array(items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": items}


_STRING = {"type": "string"}
_FINDINGS = _array(
    _object(
        {
            "severity": {"type": "string", "enum": list(SEVERITIES)},
            "path": _STRING,
            "problem": _STRING,
        }
    )
)

REQUIREMENTS_SCHEMA = _object(
    {
        "criteria": _array(_STRING),
        "interface": _array(_object({"module": _STRING, "declarations": _STRING})),
        "assumptions": _array(_STRING),
    }
)
ACCEPTANCE_SCHEMA = _object(
    {
        "cases": _array(
            _object(
                {
                    "criterion": _STRING,
                    "setup": _STRING,
                    "expression": _STRING,
                    "expected_json": _STRING,
                    "raises": _STRING,
                }
            )
        )
    }
)
REVIEW_SCHEMA = _object(
    {
        "summary": _STRING,
        "criteria": _array(
            _object({"id": _STRING, "met": {"type": "boolean"}, "reason": _STRING})
        ),
        "findings": _FINDINGS,
    }
)
SECURITY_SCHEMA = _object({"summary": _STRING, "findings": _FINDINGS})


@dataclass(frozen=True)
class InterfaceModule:
    module: str
    # Python signatures without bodies.
    declarations: str


@dataclass(frozen=True)
class Requirements:
    """What the code must do, agreed before anyone writes code or tests."""

    criteria: tuple[str, ...]
    interface: tuple[InterfaceModule, ...]
    assumptions: tuple[str, ...] = ()

    @property
    def by_id(self) -> dict[str, str]:
        return {f"AC{n}": text for n, text in enumerate(self.criteria, 1)}

    @classmethod
    def parse(cls, data: Any) -> "Requirements":
        criteria = _strings(data, "criteria")
        if not 0 < len(criteria) <= MAX_CRITERIA:
            raise InvalidAnswerError(
                f"Return between 1 and {MAX_CRITERIA} acceptance criteria"
            )
        modules = []
        for entry in _entries(data, "interface"):
            module = _text(entry, "module")
            if not all(part.isidentifier() for part in module.split(".")):
                raise InvalidAnswerError(
                    f"Not an importable module name: {module!r}"
                )
            declarations = _text(entry, "declarations")
            _parse_python(declarations, "exec", f"The declarations of {module}")
            modules.append(InterfaceModule(module, declarations))
        if not modules:
            raise InvalidAnswerError("The interface needs at least one module")
        return cls(criteria, tuple(modules), _strings(data, "assumptions"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "criteria": list(self.criteria),
            "interface": [asdict(module) for module in self.interface],
            "assumptions": list(self.assumptions),
        }

    def describe(self) -> str:
        """The requirements as text for a prompt."""
        lines = ["Acceptance criteria:"]
        lines += [f"- {key}: {text}" for key, text in self.by_id.items()]
        if self.assumptions:
            lines += ["", "Assumptions:", *(f"- {a}" for a in self.assumptions)]
        lines += ["", "Public interface:"]
        for entry in self.interface:
            lines += [f"Module {entry.module}:", entry.declarations, ""]
        return "\n".join(lines).rstrip()


@dataclass(frozen=True)
class AcceptanceCase:
    """One observation of the code, and what it must show.

    Only setup and expression are ever given to the code under test.
    """

    criterion: str
    setup: str
    expression: str
    # JSON text. Empty when the expression must raise instead.
    expected_json: str = ""
    # Name of an exception class. Empty when a value is expected.
    raises: str = ""

    @property
    def expected(self) -> Any:
        return json.loads(self.expected_json)


@dataclass(frozen=True)
class AcceptanceSuite:
    cases: tuple[AcceptanceCase, ...]

    @classmethod
    def parse(cls, data: Any, requirements: Requirements) -> "AcceptanceSuite":
        entries = _entries(data, "cases")
        if not 0 < len(entries) <= MAX_CASES:
            raise InvalidAnswerError(f"Return between 1 and {MAX_CASES} cases")
        cases = tuple(
            _parse_case(entry, number, requirements)
            for number, entry in enumerate(entries, 1)
        )
        missing = requirements.by_id.keys() - {case.criterion for case in cases}
        if missing:
            raise InvalidAnswerError(
                f"These criteria have no case: {', '.join(sorted(missing))}"
            )
        return cls(cases)

    def to_dict(self) -> dict[str, Any]:
        return {"cases": [asdict(case) for case in self.cases]}


def _parse_case(
    entry: Any, number: int, requirements: Requirements
) -> AcceptanceCase:
    where = f"Case {number}"
    case = AcceptanceCase(
        criterion=_text(entry, "criterion"),
        setup=_text(entry, "setup", allow_empty=True),
        expression=_text(entry, "expression").strip(),
        expected_json=_text(entry, "expected_json", allow_empty=True).strip(),
        raises=_text(entry, "raises", allow_empty=True).strip(),
    )
    if case.criterion not in requirements.by_id:
        raise InvalidAnswerError(f"{where} names an unknown criterion")

    setup = _parse_python(case.setup, "exec", f"The setup of case {number}")
    expression = _parse_python(
        case.expression, "eval", f"The expression of case {number}"
    )
    # A verdict reached inside the sandbox could be forged there, and it would
    # show the code under test what is expected.
    if any(isinstance(node, ast.Assert) for node in ast.walk(setup)):
        raise InvalidAnswerError(f"{where} uses assert; observe a value instead")
    if isinstance(expression.body, (ast.Compare, ast.BoolOp)) or (
        isinstance(expression.body, ast.UnaryOp)
        and isinstance(expression.body.op, ast.Not)
    ):
        raise InvalidAnswerError(
            f"{where} compares inside the expression. Return the value itself "
            "and put what it should be in expected_json"
        )

    if bool(case.expected_json) == bool(case.raises):
        raise InvalidAnswerError(
            f"{where} needs either expected_json or raises, and not both"
        )
    if case.raises:
        if not case.raises.isidentifier():
            raise InvalidAnswerError(f"{where}: raises must be a class name")
        if case.raises in ("Exception", "BaseException"):
            # A missing function would pass as well.
            raise InvalidAnswerError(f"{where} must name a specific exception")
    else:
        try:
            case.expected
        except (ValueError, RecursionError) as exc:
            raise InvalidAnswerError(
                f"{where}: expected_json is not valid JSON: {exc}"
            ) from exc
    return case


@dataclass(frozen=True)
class Finding:
    severity: str
    path: str
    problem: str

    @property
    def blocking(self) -> bool:
        return self.severity in BLOCKING_SEVERITIES


@dataclass(frozen=True)
class Verdict:
    id: str
    met: bool
    reason: str


@dataclass(frozen=True)
class Review:
    """What a reviewer reported. It has no say in what follows from it."""

    summary: str
    findings: tuple[Finding, ...]
    criteria: tuple[Verdict, ...] = ()

    @classmethod
    def parse(
        cls,
        data: Any,
        files: dict[str, str],
        requirements: Requirements | None = None,
    ) -> "Review":
        """Pass requirements when the review must judge each criterion."""
        findings = []
        for entry in _entries(data, "findings"):
            finding = Finding(
                severity=_text(entry, "severity"),
                path=_text(entry, "path"),
                problem=_text(entry, "problem"),
            )
            if finding.severity not in SEVERITIES:
                raise InvalidAnswerError(f"Unknown severity: {finding.severity}")
            if finding.path not in files:
                raise InvalidAnswerError(
                    f"A finding names a file that does not exist: {finding.path}"
                )
            findings.append(finding)

        verdicts = []
        if requirements is not None:
            for entry in _entries(data, "criteria"):
                met = entry.get("met") if isinstance(entry, dict) else None
                if not isinstance(met, bool):
                    raise InvalidAnswerError("'met' must be true or false")
                verdicts.append(
                    Verdict(_text(entry, "id"), met, _text(entry, "reason"))
                )
            if sorted(v.id for v in verdicts) != sorted(requirements.by_id):
                raise InvalidAnswerError(
                    "Judge each acceptance criterion exactly once: "
                    + ", ".join(requirements.by_id)
                )
        return cls(_text(data, "summary"), tuple(findings), tuple(verdicts))

    @property
    def problems(self) -> tuple[str, ...]:
        """What must be fixed before the code is acceptable."""
        unmet = [f"{v.id} is not met: {v.reason}" for v in self.criteria if not v.met]
        return (
            *unmet,
            *(
                f"[{f.severity}] {f.path}: {f.problem}"
                for f in self.findings
                if f.blocking
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "criteria": [asdict(verdict) for verdict in self.criteria],
            "findings": [asdict(finding) for finding in self.findings],
        }


def _field(data: Any, name: str) -> Any:
    if not isinstance(data, dict) or name not in data:
        raise InvalidAnswerError(f"The field '{name}' is missing")
    return data[name]


def _text(data: Any, name: str, allow_empty: bool = False) -> str:
    value = _field(data, name)
    if not isinstance(value, str) or not (allow_empty or value.strip()):
        raise InvalidAnswerError(f"'{name}' must be a non-empty string")
    return value


def _entries(data: Any, name: str) -> list[Any]:
    value = _field(data, name)
    if not isinstance(value, list):
        raise InvalidAnswerError(f"'{name}' must be a list")
    return value


def _strings(data: Any, name: str) -> tuple[str, ...]:
    values = _entries(data, name)
    if not all(isinstance(value, str) and value.strip() for value in values):
        raise InvalidAnswerError(f"'{name}' must hold non-empty strings")
    return tuple(values)


def _parse_python(source: str, mode: str, what: str) -> Any:
    try:
        return ast.parse(source, mode=mode)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
        raise InvalidAnswerError(f"{what} is not valid Python: {exc}") from exc
