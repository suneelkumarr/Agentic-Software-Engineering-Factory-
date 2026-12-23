import json
from decimal import Decimal

import httpx2
import pytest

from app.live_run import main as live_run
from app.main import create_application
from app.models import (
    BudgetedModel,
    ClaudeModel,
    CostBound,
    FakeModel,
    LanguageModel,
    ModelBudget,
    ModelBudgetExceededError,
    ModelConfigurationError,
    ModelMessage,
    ModelOutputTruncatedError,
    ModelRefusedError,
    ModelRequest,
    ModelResponse,
    ModelUnavailableError,
    create_budget_from_env,
)
from app.models.pricing import CLAUDE_PRICES
from app.schemas.task import TaskRequest, TaskStatus
from tests.support import FakeFactory
from tests.test_models import REQUEST, claude, stream_body


class PricedModel(LanguageModel):
    """Can cost 1 dollar, plus 1 dollar per 16,000 output tokens."""

    def __init__(self, inner=None, cost="1.5", error=None):
        self.inner = inner
        self.cost = Decimal(cost)
        self.error = error
        self.limits = []

    def cost_bound(self, request):
        return CostBound(Decimal(1), Decimal(1) / 16_000, 64_000)

    def generate(self, request):
        self.limits.append(request.max_output_tokens)
        if self.error:
            raise self.error
        text = self.inner.generate(request).text if self.inner else "{}"
        name = self.inner.name if self.inner else "priced"
        return ModelResponse(text, name, cost_usd=self.cost)


def test_real_costs_add_up_across_agents():
    budget = ModelBudget("20")
    for agent in ("tester", "developer", "tester"):
        BudgetedModel(PricedModel(), budget, agent).generate(REQUEST)

    assert budget.spent_usd == Decimal("4.5")
    assert budget.report() == {
        "cost_usd": 4.5,
        "calls": 3,
        "calls_with_estimated_cost": 0,
        "by_agent_usd": {"tester": 3.0, "developer": 1.5},
        "budget_usd": 20.0,
        "budget_spent_usd": 4.5,
    }
    assert budget.report(first_call=2)["cost_usd"] == 1.5


def test_answers_get_shorter_and_then_calls_stop_before_the_limit():
    budget = ModelBudget("7")
    # Both calls cost the most they can.
    model = PricedModel(cost="5")
    limited = BudgetedModel(model, budget, "developer")
    limited.generate(REQUEST)
    model.cost = Decimal(2)
    limited.generate(REQUEST)
    with pytest.raises(ModelBudgetExceededError, match="MODEL_BUDGET_USD"):
        limited.generate(REQUEST)

    assert model.limits == [64_000, 16_000]
    assert budget.spent_usd == budget.limit_usd


@pytest.mark.parametrize(
    "error, spent",
    [
        (ModelOutputTruncatedError("cut off", Decimal("3")), "3"),
        (ModelUnavailableError("busy", Decimal(0)), "0"),
        # Unknown, so the whole reservation counts.
        (ModelUnavailableError("connection lost"), "5"),
        (KeyboardInterrupt(), "5"),
    ],
)
def test_failed_calls_count_too(error, spent):
    budget = ModelBudget("10")
    with pytest.raises(type(error)):
        BudgetedModel(PricedModel(error=error), budget, "a").generate(REQUEST)
    assert budget.spent_usd == Decimal(spent)


def test_calls_in_progress_are_reserved():
    budget = ModelBudget("6")
    budget.reserve(PricedModel(), REQUEST)
    with pytest.raises(ModelBudgetExceededError):
        budget.reserve(PricedModel(), REQUEST)


def test_a_model_without_a_price_is_never_called():
    model = FakeModel(["{}"])
    with pytest.raises(ModelConfigurationError):
        BudgetedModel(model, ModelBudget("5"), "a").generate(REQUEST)
    assert model.requests == []
    with pytest.raises(ModelConfigurationError, match="No price"):
        ClaudeModel(model="claude-unknown").cost_bound(REQUEST)


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "five", "$5"])
def test_invalid_budgets_are_refused(value):
    with pytest.raises(ModelConfigurationError, match="positive"):
        create_budget_from_env({"MODEL_BUDGET_USD": value})


def test_there_is_a_budget_by_default():
    assert create_budget_from_env({}).limit_usd == 5
    budget = create_budget_from_env({"MODEL_BUDGET_USD": "0.5"})
    assert budget.limit_usd == Decimal("0.5")


# The Claude adapter


def sse(usage, stop_reason="end_turn", model="claude-opus-5-6"):
    body = stream_body(stop_reason=stop_reason).replace("claude-opus-5-6", model)
    old = '"usage": {"output_tokens": 7}'
    assert old in body
    return body.replace(old, f'"usage": {json.dumps(usage)}')


def answering(text, sent=None):
    def handler(request):
        if sent is not None:
            sent.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, text=text
        )

    return claude(handler)


def test_claude_cost_uses_the_price_of_each_kind_of_token():
    usage = {
        "input_tokens": 1000,
        "cache_creation_input_tokens": 2000,
        "cache_read_input_tokens": 3000,
        "output_tokens": 4000,
    }
    response = answering(sse(usage)).generate(REQUEST)
    # 1000 x $4 + 2000 x $5 + 3000 x $0.20 + 4000 x $20, per million
    assert response.cost_usd == Decimal("0.0946")
    assert response.usage == {"input_tokens": 6000, "output_tokens": 4000}


def test_claude_cost_includes_the_attempt_that_was_refused():
    def attempt(kind, model, output):
        return {
            "type": kind,
            "model": model,
            "input_tokens": 1000,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": output,
        }

    usage = {
        "input_tokens": 1000,
        "output_tokens": 200,
        "iterations": [
            attempt("message", "claude-opus-5-6", 100),
            attempt("fallback_message", "claude-opus-4-8", 200),
        ],
    }
    response = answering(sse(usage, model="claude-opus-4-8")).generate(REQUEST)
    # (1000 x $4 + 100 x $20) + (1000 x $5 + 200 x $25), per million
    assert response.cost_usd == Decimal("0.016")


@pytest.mark.parametrize(
    "stop_reason, error",
    [("max_tokens", ModelOutputTruncatedError), ("refusal", ModelRefusedError)],
)
def test_claude_reports_the_cost_of_unusable_answers(stop_reason, error):
    usage = {"input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 1000}
    with pytest.raises(error) as caught:
        answering(sse(usage, stop_reason)).generate(REQUEST)
    assert caught.value.cost_usd == Decimal("0.02")


def test_claude_cost_is_unknown_when_the_answer_was_interrupted():
    body = stream_body().split("event: message_delta")[0]
    with pytest.raises(ModelUnavailableError) as caught:
        answering(body).generate(REQUEST)
    assert caught.value.cost_usd is None


@pytest.mark.parametrize(
    "failure, cost",
    [(httpx2.ConnectError("x"), 0), (httpx2.ReadTimeout("x"), None)],
)
def test_claude_connection_failures(failure, cost):
    def handler(request):
        raise failure

    with pytest.raises(ModelUnavailableError) as caught:
        claude(handler).generate(REQUEST)
    assert caught.value.cost_usd == cost


def test_http_errors_cost_nothing():
    def handler(request):
        return httpx2.Response(
            529, json={"type": "error", "error": {"type": "x", "message": "no"}}
        )

    with pytest.raises(ModelUnavailableError) as caught:
        claude(handler).generate(REQUEST)
    assert caught.value.cost_usd == 0


def test_claude_sends_the_lowered_limit():
    sent = []
    model = answering(stream_body(), sent)
    BudgetedModel(model, ModelBudget("2"), "a").generate(REQUEST)

    bound = model.cost_bound(REQUEST)
    assert 16_000 < sent[0]["max_tokens"] < 64_000
    assert bound.total(sent[0]["max_tokens"]) <= 2


def test_the_bound_covers_a_refusal_at_the_end_of_a_long_answer():
    bound = ClaudeModel().cost_bound(REQUEST)
    # ($20 + $25) per million, and 10% more for US-only inference
    assert bound.usd_per_output_token == Decimal("0.0000495")
    text = ModelMessage("user", "é" * 1000)
    longer = ClaudeModel().cost_bound(ModelRequest("", (text,)))
    assert longer.input_usd > 2000 * (5 + Decimal("6.25")) / 1_000_000


def test_models_without_fallbacks_do_not_ask_for_one():
    sent = []
    model = answering(stream_body(), sent)
    model._model = "claude-haiku-5-5"
    model.generate(REQUEST)
    assert "fallbacks" not in sent[0]


def test_every_fallback_has_a_price():
    for price in CLAUDE_PRICES.values():
        assert set(price.fallbacks) <= CLAUDE_PRICES.keys()


# The whole factory


def factory_with(budget, cost="1.5"):
    factory = FakeFactory()
    factory.models = {
        name: BudgetedModel(PricedModel(model, cost), budget, name)
        for name, model in factory.models.items()
    }
    return factory.agents()


def run(tmp_path, budget):
    pipeline = create_application(
        database_path=tmp_path / "e.db",
        workspace_root=tmp_path / "w",
        agents=factory_with(budget),
        budget=budget,
        sleep=lambda seconds: None,
    )
    pipeline.submit(TaskRequest("Add numbers", "developer"))
    return pipeline, pipeline.run_until_idle()


def test_a_task_within_the_budget_records_its_cost(tmp_path):
    pipeline, (record,) = run(tmp_path, ModelBudget("20"))

    assert record.status == TaskStatus.DONE
    assert record.output["cost"]["cost_usd"] == 7.5
    assert len(record.output["cost"]["by_agent_usd"]) == 5
    saved = pipeline.orchestrator.get_execution(record.execution_id)
    assert saved.output["cost"] == record.output["cost"]


def test_a_task_that_reaches_the_budget_is_blocked_and_not_retried(tmp_path):
    budget = ModelBudget("7")
    pipeline, records = run(tmp_path, budget)

    assert [r.status for r in records] == [TaskStatus.BLOCKED]
    assert "budget" in records[0].error
    assert records[0].output["cost"]["calls"] == 4
    assert budget.spent_usd <= budget.limit_usd
    assert pipeline.dead_letter_queue.size() == 1


# The live run, without a live model


@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setenv("MODEL_PROVIDER", "anthropic")
    for name in ("MODEL_NAME", "VERIFICATION_MODEL_NAME", "MODEL_BUDGET_USD"):
        monkeypatch.delenv(name, raising=False)


def must_not_run(**kwargs):
    raise AssertionError("The live run started")


def test_live_run_spends_nothing_without_yes(ready, capsys):
    assert live_run([], must_not_run) == 0
    assert "Cost limit: $2" in capsys.readouterr().out


def test_live_run_checks_the_setup_first(ready, monkeypatch, capsys):
    assert live_run(["--yes", "--budget", "0.10"], must_not_run) == 2
    assert "too low" in capsys.readouterr().out
    monkeypatch.delenv("MODEL_PROVIDER")
    assert live_run(["--yes"], must_not_run) == 2


def test_live_run_reports_the_cost(ready, tmp_path, capsys):
    def create(budget):
        return create_application(
            database_path=tmp_path / "e.db",
            workspace_root=tmp_path / "w",
            agents=factory_with(budget, cost="0.1"),
            budget=budget,
        )

    assert live_run(["--yes", "--budget", "9"], create) == 0
    output = capsys.readouterr().out
    assert "developer: $0.1000" in output
    assert "Total: $0.5000 of $9" in output
