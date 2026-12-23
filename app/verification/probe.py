"""Runs inside the sandbox and reports what the generated code does.

It is copied there, so it uses only the standard library. Nothing here is
trusted: the generated code runs in the same process and can change whatever
this reports. It is therefore never told what is expected, and the verdict is
reached outside, in acceptance.py.

Usage: probe.py SCRATCH WORKSPACE CASE_SECONDS [CASE_NUMBER]
"""

import json
import subprocess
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


def main(scratch, workspace, case_seconds, number=None):
    scratch = Path(scratch)
    cases = json.loads((scratch / "cases.json").read_text("utf-8"))
    if number is not None:
        sys.path.insert(0, workspace)
        observation = json.dumps(observe(cases[int(number)]))
        (scratch / f"observation-{number}.json").write_text(observation, "utf-8")
        return

    # Each case gets its own process, so that one cannot affect the next.
    observations = {}
    for number in range(len(cases)):
        try:
            subprocess.run(
                [
                    *(sys.executable, "-B", "-P", __file__),
                    *(str(scratch), workspace, case_seconds, str(number)),
                ],
                stdin=subprocess.DEVNULL,
                timeout=float(case_seconds),
            )
            path = scratch / f"observation-{number}.json"
            observations[number] = json.loads(path.read_text("utf-8"))
        except subprocess.TimeoutExpired:
            observations[number] = {"timed_out": True}
        except (OSError, ValueError, RecursionError):
            # The process ended without an observation, which counts as failed.
            pass
    (scratch / "observations.json").write_text(json.dumps(observations), "utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
