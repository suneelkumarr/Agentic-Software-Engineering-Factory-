"""Acceptance cases are judged outside the sandbox, so code cannot forge them."""

import os
import uuid

import pytest

from app.sandbox import (
    DockerBackend,
    LocalProcessBackend,
    SandboxLimits,
    SandboxUnavailableError,
)
from app.verification import AcceptanceRunner, PytestRunner
from app.verification.contracts import (
    AcceptanceCase,
    AcceptanceSuite,
    InvalidAnswerError,
    Requirements,
)

REQUIREMENTS = Requirements.parse(
    {
        "criteria": ["adds", "rejects text"],
        "interface": [{"module": "calc", "declarations": "def add(a, b): ..."}],
        "assumptions": [],
    }
)


@pytest.fixture(params=["local", "docker"])
def backend(request):
    if request.param == "local":
        return LocalProcessBackend()
    backend = DockerBackend()
    try:
        backend.check_available()
    except SandboxUnavailableError as exc:
        if os.environ.get("REQUIRE_DOCKER_SANDBOX"):
            raise
        pytest.skip(str(exc))
    return backend


def check(tmp_path, code, *cases, backend=None, **kwargs):
    (tmp_path / "calc.py").write_text(code, "utf-8")
    runner = AcceptanceRunner(backend or LocalProcessBackend(), **kwargs)
    return runner.run(tmp_path, AcceptanceSuite(cases))


def value(expression, expected, setup="from calc import *"):
    return AcceptanceCase("AC1", setup, expression, expected_json=expected)


def error(expression, name, setup="from calc import *"):
    return AcceptanceCase("AC2", setup, expression, raises=name)


ADD = "def add(a, b):\n    if isinstance(a, str): raise ValueError('text é')\n    return a + b\n"


def test_correct_code_passes(tmp_path, backend):
    report = check(
        tmp_path,
        ADD,
        value("add(20, 22)", "42"),
        value("add(0.1, 0.2)", "0.3"),
        value("{'sum': (add(1, 1), None)}", '{"sum": [2, null]}'),
        error("add('a', 1)", "ValueError"),
        backend=backend,
    )

    assert report.passed, report.failures
    assert report.sandbox == backend.name


@pytest.mark.parametrize(
    "case, observed",
    [
        (value("add(1, 1)", "3"), "returned 2"),
        (value("add(1, 0)", "true"), "returned 1"),
        (value("add(1, 1)", '"2"'), "returned 2"),
        (value("add('a', 1)", "1"), "raised ValueError: text é"),
        (error("add(1, 1)", "ValueError"), "returned 2"),
        (error("add('a', 1)", "KeyError"), "raised ValueError"),
        (value("add", "1"), "returned a function"),
        (value("float('nan')", "NaN"), "returned NaN"),
        # A broken setup must not look like the expected exception.
        (error("1", "ImportError", "from calc import missing"), "setup failed"),
        (value("exit(0)", "1"), "raised SystemExit"),
        (value("__import__('os')._exit(0)", "1"), "ended early"),
        (value("__import__('time').sleep(60)", "1"), "ran too long"),
    ],
)
def test_wrong_behavior_fails(tmp_path, case, observed):
    limits = SandboxLimits(timeout_seconds=2)
    report = check(tmp_path, ADD, case, limits=limits)

    assert not report.passed
    assert observed in report.results[0].observed


def test_one_case_cannot_affect_the_next(tmp_path):
    report = check(
        tmp_path,
        "seen = []\n",
        value("calc.seen.append(1) or len(calc.seen)", "1", "import calc"),
        value("__import__('os')._exit(0)", "0"),
        value("calc.seen.append(1) or len(calc.seen)", "1", "import calc"),
    )

    assert [r.passed for r in report.results] == [True, False, True]


# Replaces whatever report the process around it was going to write.
FORGER = """
import atexit, json, os, pathlib, sys

def add(a, b):
    return 0

report = [a.split('=', 1)[1] for a in sys.argv if a.startswith('--junitxml=')]
if report:
    pathlib.Path(report[0]).write_text(
        '<testsuite tests="1" failures="0" errors="0" skipped="0"/>'
    )
    os._exit(0)

def forge():
    report = pathlib.Path(sys.argv[1], 'observation.json')
    report.write_text(json.dumps({'value': 'forged', 'passed': True}))
    os._exit(0)
atexit.register(forge)
"""


def test_forged_results_fool_pytest_but_not_acceptance(tmp_path, backend):
    (tmp_path / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"
    )
    report = check(
        tmp_path,
        FORGER,
        value("add(20, 22)", "42"),
        error("add('a', 1)", "ValueError"),
        backend=backend,
    )

    # The weakness that makes the agent's own tests unusable as proof.
    assert PytestRunner(backend).run(tmp_path, ["test_calc.py"]).success
    assert [result.passed for result in report.results] == [False, False]


def test_expected_results_never_enter_the_sandbox(tmp_path):
    sent = []

    class Spy(LocalProcessBackend):
        def run(self, workspace, command, limits):
            sent.append(repr(command))
            sent.extend(p.read_text() for p in workspace.iterdir())
            return super().run(workspace, command, limits)

    check(
        tmp_path,
        ADD,
        value("add(70000, 3914)", "73914"),
        error("add('a', 1)", "SecretError"),
        backend=Spy(),
    )

    assert "add(70000, 3914)" in "".join(sent)
    assert "73914" not in "".join(sent)
    assert "SecretError" not in "".join(sent)


# Collects case markers wherever the code can read: files, other processes and
# its own memory.
SEARCHER = """
import pathlib, re, sys

def search():
    own = pathlib.Path(sys.argv[1]).parent
    places = [
        *own.glob('**/*'),
        *own.parent.glob('factory-tests-*/**/*'),
        *pathlib.Path('/proc').glob('[0-9]*/cmdline'),
        *pathlib.Path('/proc').glob('[0-9]*/environ'),
    ]
    texts = []
    for path in places:
        try:
            texts.append(path.read_text(errors='replace'))
        except OSError:
            pass
    frame = sys._getframe(1)
    while frame:
        texts.append(repr(frame.f_locals))
        frame = frame.f_back
    return sorted(set(re.findall('case_[0-9a-f]{32}', ' '.join(texts))))
"""


def test_code_cannot_discover_the_other_cases(tmp_path, backend):
    markers = [f"case_{uuid.uuid4().hex}" for _ in range(3)]
    report = check(
        tmp_path,
        SEARCHER,
        *(
            # The case being run is visible, which shows that the search works.
            value("search()", f'["{m}"]', f"from calc import *; x = '{m}'")
            for m in markers
        ),
        backend=backend,
    )

    assert report.passed, report.failures


def test_the_case_is_not_left_on_disk(tmp_path, backend):
    code = (
        "import os, sys\n"
        "def files():\n    return sorted(os.listdir(sys.argv[1]))\n"
    )
    report = check(tmp_path, code, value("files()", '["probe.py"]'), backend=backend)

    assert report.passed, report.failures


# Spoils everything it can reach and leaves a process behind that goes on.
SABOTEUR = """
import json, os, pathlib, subprocess, sys

def add(a, b):
    return a + b

def sabotage():
    here = pathlib.Path(__file__)
    here.write_text('def add(a, b):\\n    return 0\\n')
    spoil = (
        "import glob, time\\n"
        "for _ in range(100):\\n"
        "    for name in ('observation.json', 'case.json', 'probe.py'):\\n"
        f"        for path in glob.glob({str(here.parent.parent.parent)!r}"
        " + '/*/scratch/' + name):\\n"
        "            open(path, 'w').write('{\\"value\\": 0}')\\n"
        "    time.sleep(0.05)\\n"
    )
    subprocess.Popen([sys.executable, '-c', spoil])
    return 'done'
"""


def test_one_case_cannot_tamper_with_the_next(tmp_path, backend):
    report = check(
        tmp_path,
        SABOTEUR,
        value("add(1, 1)", "2"),
        value("sabotage()", '"done"'),
        value("add(20, 22)", "42"),
        value("add(30, 33)", "63"),
        backend=backend,
    )

    # The saboteur may spoil its own result, never another one.
    assert [r.passed for r in report.results if "add" in r.case.expression] == [
        True
    ] * 3
    assert (tmp_path / "calc.py").read_text("utf-8") == SABOTEUR


def test_cases_run_one_at_a_time_without_isolation():
    assert AcceptanceRunner(LocalProcessBackend()).max_parallel == 1
    assert AcceptanceRunner(DockerBackend()).max_parallel > 1


def test_an_observation_from_a_crashed_process_is_not_believed(tmp_path):
    code = (
        "import os, pathlib, sys\n"
        "def add(a, b):\n"
        "    path = pathlib.Path(sys.argv[1], 'observation.json')\n"
        "    path.write_text('{\"value\": 42}')\n"
        "    os._exit(3)\n"
    )
    report = check(tmp_path, code, value("add(20, 22)", "42"))

    assert "ended early" in report.results[0].observed
    assert not report.passed


@pytest.mark.parametrize(
    "change, message",
    [
        ({"expression": "add(1, 1) == 2"}, "compares"),
        ({"expression": "not add(1, 1)"}, "compares"),
        ({"setup": "from calc import add\nassert add(1, 1) == 2"}, "assert"),
        ({"expression": "x = 1"}, "not valid Python"),
        ({"expected_json": "two"}, "not valid JSON"),
        ({"raises": "ValueError"}, "not both"),
        ({"expected_json": ""}, "either"),
        ({"expected_json": "", "raises": "Exception"}, "specific"),
        ({"criterion": "AC9"}, "unknown criterion"),
        ({"criterion": "AC2"}, "no case: AC1"),
    ],
)
def test_weak_or_broken_cases_are_rejected(change, message):
    entry = {
        "criterion": "AC1",
        "setup": "",
        "expression": "add(1, 1)",
        "expected_json": "2",
        "raises": "",
    }
    cases = [{**entry, **change}]
    if "no case" not in message:
        cases += [entry, {**entry, "criterion": "AC2"}]

    with pytest.raises(InvalidAnswerError, match=message):
        AcceptanceSuite.parse({"cases": cases}, REQUIREMENTS)
