import json
from decimal import Decimal
from typing import Any

from app.models.base import (
    CostBound,
    LanguageModel,
    ModelRequest,
    ModelResponse,
)
from app.models.errors import (
    ModelConfigurationError,
    ModelError,
    ModelOutputError,
    ModelOutputTruncatedError,
    ModelRefusedError,
    ModelUnavailableError,
)
from app.models.pricing import CLAUDE_PRICES, US_INFERENCE_FACTOR

# What the API adds to a prompt, for example to explain the JSON schema.
PROMPT_OVERHEAD_TOKENS = 2_000

DEFAULT_CLAUDE_MODEL = "claude-opus-5-6"

# An error in the middle of a streamed answer still has HTTP status 200, so
# only its type shows that it is temporary.
TEMPORARY_ERROR_TYPES = frozenset(
    {"api_error", "overloaded_error", "rate_limit_error", "timeout_error"}
)


class ClaudeModel(LanguageModel):
    """Claude through the official Anthropic SDK.

    The SDK reads credentials from the environment (ANTHROPIC_API_KEY) and
    retries transient failures itself, so neither is handled here.
    """

    def __init__(
        self,
        model: str = DEFAULT_CLAUDE_MODEL,
        max_tokens: int = 64000,
        effort: str = "medium",
        client: Any | None = None,
    ):
        try:
            import anthropic
            import httpx2
        except ImportError as exc:
            raise ModelConfigurationError(
                "The anthropic package is not installed; "
                "run: pip install -r requirements.txt"
            ) from exc

        self._sdk = anthropic
        self._not_connected = (httpx2.ConnectError, httpx2.ConnectTimeout)
        self._model = model
        self._max_tokens = max_tokens
        self._effort = effort
        self._client = client

    def cost_bound(self, request: ModelRequest) -> CostBound:
        price = CLAUDE_PRICES.get(self._model)
        if price is None:
            raise ModelConfigurationError(
                f"No price is known for the model '{self._model}', so its cost "
                "cannot be limited; add it to app/models/pricing.py"
            )
        # A token is at least one byte, so this never counts too few.
        prompt = (
            request.system
            + "".join(message.content for message in request.messages)
            + json.dumps(request.response_schema)
        )
        tokens = len(prompt.encode("utf-8", "replace")) + PROMPT_OVERHEAD_TOKENS

        own = price.rates_for(tokens)
        input_usd = own.cost(cache_write_tokens=tokens)
        output_usd = own.cost(output_tokens=1)
        if price.fallbacks:
            # The model can write a long answer, refuse at its end, and leave
            # the fallback model to write another one.
            others = [
                CLAUDE_PRICES[name].rates_for(tokens) for name in price.fallbacks
            ]
            input_usd += max(o.cost(cache_write_tokens=tokens) for o in others)
            output_usd += max(o.cost(output_tokens=1) for o in others)
        return CostBound(
            input_usd * US_INFERENCE_FACTOR,
            output_usd * US_INFERENCE_FACTOR,
            self._output_limit(request),
        )

    def _output_limit(self, request: ModelRequest) -> int:
        return min(self._max_tokens, request.max_output_tokens or self._max_tokens)

    def generate(self, request: ModelRequest) -> ModelResponse:
        output_config: dict[str, Any] = {"effort": self._effort}
        if request.response_schema is not None:
            output_config["format"] = {
                "type": "json_schema",
                "schema": request.response_schema,
            }

        # With fallbacks, the API retries a safety refusal on another Claude
        # model. Some models have none to offer.
        fallbacks: dict[str, Any] = {}
        price = CLAUDE_PRICES.get(self._model)
        if price is None or price.fallbacks:
            fallbacks = {
                "betas": ["server-side-fallback-2026-07-01"],
                "fallbacks": "default",
            }

        sdk = self._sdk
        try:
            if self._client is None:
                self._client = sdk.Anthropic()

            # Streaming avoids HTTP timeouts on long answers.
            with self._client.beta.messages.stream(
                model=self._model,
                max_tokens=self._output_limit(request),
                system=request.system,
                messages=[
                    {"role": message.role, "content": message.content}
                    for message in request.messages
                ],
                output_config=output_config,
                cache_control={"type": "ephemeral"},
                **fallbacks,
            ) as stream:
                message = stream.get_final_message()
        except (
            sdk.AuthenticationError,
            sdk.PermissionDeniedError,
            sdk.NotFoundError,
        ) as exc:
            raise ModelConfigurationError(
                f"Claude rejected the credentials or model name: {exc}",
                self._failure_cost(exc),
            ) from exc
        except (sdk.RateLimitError, sdk.APIConnectionError) as exc:
            raise ModelUnavailableError(
                f"Claude is unavailable: {exc}", self._failure_cost(exc)
            ) from exc
        except sdk.APIStatusError as exc:
            if exc.status_code >= 500 or exc.type in TEMPORARY_ERROR_TYPES:
                raise ModelUnavailableError(
                    f"Claude is unavailable: {exc}", self._failure_cost(exc)
                ) from exc
            raise ModelError(
                f"Claude rejected the request: {exc}", self._failure_cost(exc)
            ) from exc
        except sdk.AnthropicError as exc:
            raise ModelError(f"Claude request failed: {exc}") from exc
        except TypeError as exc:
            # The SDK reports missing credentials as a plain TypeError.
            if "authentication" not in str(exc):
                raise
            raise ModelConfigurationError(
                "No Claude credentials found; set ANTHROPIC_API_KEY",
                Decimal(0),
            ) from exc

        if message.stop_reason is None:
            # The usage is only complete at the end of an answer.
            raise ModelUnavailableError("Claude's answer was interrupted")
        usage, cost = self._usage_and_cost(message)
        if message.stop_reason == "refusal":
            raise ModelRefusedError("Claude declined the request", cost)
        if message.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise ModelOutputTruncatedError(
                "The answer was cut off at the length limit "
                f"({message.stop_reason})",
                cost,
            )
        if message.stop_reason == "schema_enforcement_failed":
            raise ModelOutputError(
                "The answer did not match the required JSON schema", cost
            )
        if message.stop_reason != "end_turn":
            raise ModelOutputError(
                f"The answer stopped early ({message.stop_reason})", cost
            )

        texts = [block.text for block in message.content if block.type == "text"]
        if not texts:
            raise ModelOutputError("The answer contained no text", cost)

        return ModelResponse(
            text="".join(texts),
            model=message.model,
            usage=usage,
            cost_usd=cost,
        )

    def _failure_cost(self, exc: Exception) -> Decimal | None:
        """Zero when Claude cannot have started to answer, else unknown."""
        if isinstance(exc, self._sdk.APIStatusError):
            return Decimal(0) if exc.status_code >= 400 else None
        if isinstance(exc.__cause__, self._not_connected):
            return Decimal(0)
        return None

    def _usage_and_cost(
        self, message: Any
    ) -> tuple[dict[str, int], Decimal | None]:
        """Add up every attempt, as a refused one can be billed too."""
        total = {"input_tokens": 0, "output_tokens": 0}
        cost: Decimal | None = Decimal(0)
        # The top-level usage covers only the attempt that gave the answer.
        for part in message.usage.iterations or [message.usage]:
            written = part.cache_creation_input_tokens or 0
            read = part.cache_read_input_tokens or 0
            prompt = part.input_tokens + written + read
            total["input_tokens"] += prompt
            total["output_tokens"] += part.output_tokens

            price = CLAUDE_PRICES.get(getattr(part, "model", None) or message.model)
            if price is None or cost is None:
                cost = None
                continue
            cost += price.rates_for(prompt).cost(
                part.input_tokens, written, read, part.output_tokens
            )
        if cost is not None and message.usage.inference_geo == "us":
            cost *= US_INFERENCE_FACTOR
        return total, cost
