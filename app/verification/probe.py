"""Runs inside the sandbox and reports what the generated code does.

It is copied there, so it uses only the standard library. Nothing here is
trusted: the generated code runs in the same process and can change whatever
this reports. It is therefore given a single case and never told what is
expected. The verdict is reached outside, in acceptance.py.

Usage: probe.py SCRATCH WORKSPACE
"""

import json
import sys
from pathlib import Path


def describe(exc):
    return f"{type(exc).__name__}: {exc}"[:500]


def observe(case):
    namespace = {"__name__": "acceptance"}
    try:
        exec(compile(case["setup"], "<setup>", "exec"), namespace)
    except BaseException as exc:
        return {"setup_error": describe(exc)}
    try:
        value = eval(compile(case["expression"], "<expression>", "eval"), namespace)
    except BaseException as exc:
        names = [base.__name__ for base in type(exc).__mro__]
        return {"raised": names, "message": describe(exc)}
    try:
        json.dumps(value)
    except (TypeError, ValueError, RecursionError):
        return {"unusable": type(value).__name__}
    return {"value": value}


def main(scratch, workspace):
    path = Path(scratch, "case.json")
    case = json.loads(path.read_text("utf-8"))
    # Gone before any generated code is imported.
    path.unlink()
    sys.path.insert(0, workspace)
    observation = json.dumps(observe(case))
    Path(scratch, "observation.json").write_text(observation, "utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
