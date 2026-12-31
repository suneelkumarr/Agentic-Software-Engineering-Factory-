"""One small, real task against the live model, within a cost limit.

    python -m app.live_run          shows the plan and spends nothing
    python -m app.live_run --yes    runs it, which costs real money
"""

import argparse
import os
from typing import Callable, Sequence

from app.main import create_application
from app.models import (
    ModelBudget,
    ModelConfigurationError,
    ModelMessage,
    ModelRequest,
    create_model_from_env,
    create_safety_check_from_env,
    create_verification_model_from_env,
)
from app.models.budget import BUDGET_VARIABLE, MIN_OUTPUT_TOKENS
from app.pipeline import Pipeline
from app.sandbox import SandboxUnavailableError, create_sandbox_from_env
from app.schemas.task import TaskRequest, TaskStatus

DEFAULT_LIMIT_USD = "2"

# Small, with a few edge cases that a checker can catch.
TASK = (
    "Write a module slugs with a function slugify(text) that turns a title into "
    "a URL slug: lower case, every run of characters other than a-z and 0-9 "
    "replaced by one hyphen, and no hyphen at either end. Text without any such "
    "character gives an empty string. Anything but a string raises TypeError."
)


def main(
    arguments: Sequence[str] | None = None,
    create: Callable[..., Pipeline] = create_application,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.live_run")
    parser.add_argument(
        "--yes", action="store_true", help="make the paid model calls"
    )
    parser.add_argument(
        "--budget",
        metavar="USD",
        default=os.environ.get(BUDGET_VARIABLE, "").strip() or DEFAULT_LIMIT_USD,
        help=f"most the run may cost, by default {BUDGET_VARIABLE} or "
        f"{DEFAULT_LIMIT_USD}",
    )
    options = parser.parse_args(arguments)

    try:
        budget = ModelBudget(options.budget)
        _check_setup(budget)
    except (ModelConfigurationError, SandboxUnavailableError, ValueError) as exc:
        print(f"Not ready: {exc}")
        return 2

    print(f"Task: {TASK}")
    print(f"Cost limit: ${budget.limit_usd}")
    if not options.yes:
        print("Nothing was run or spent. Add --yes to run it.")
        return 0

    pipeline = create(budget=budget)
    pipeline.submit(TaskRequest(TASK, "developer"))
    records = pipeline.run_until_idle()
    for record in records:
        print(f"\nExecution {record.execution_id}: {record.status.value}")
        if record.error:
            print(f"Error: {record.error}")
        print(f"Files: {record.workspace_path}")
        cost = record.output["cost"]
        for agent, amount in cost["by_agent_usd"].items():
            print(f"  {agent}: ${amount:.4f}")
        if cost["calls_with_estimated_cost"]:
            print(
                f"  {cost['calls_with_estimated_cost']} of {cost['calls']} calls "
                "did not report their usage and are counted at their maximum"
            )

    print(f"\nTotal: ${budget.spent_usd:.4f} of ${budget.limit_usd}")
    return 0 if records[-1].status == TaskStatus.DONE else 1


def _check_setup(budget: ModelBudget) -> None:
    """Find what would stop the run, without a model call."""
    for model in (create_model_from_env(), create_verification_model_from_env()):
        if model is None:
            raise ModelConfigurationError("set MODEL_PROVIDER=anthropic")
        bound = model.cost_bound(ModelRequest("", (ModelMessage("user", TASK),)))
        least = bound.total(min(MIN_OUTPUT_TOKENS, bound.max_output_tokens))
        if least > budget.limit_usd:
            raise ModelConfigurationError(
                f"a limit of ${budget.limit_usd} is too low, because one call "
                f"could cost up to ${least:.2f}"
            )
    create_safety_check_from_env()
    create_sandbox_from_env().check_available()


if __name__ == "__main__":
    raise SystemExit(main())
