from typing import Any

from app.models.base import LanguageModel, ModelRequest, ModelResponse
from app.models.errors import (
    ModelConfigurationError,
    ModelError,
    ModelOutputError,
    ModelOutputTruncatedError,
    ModelRefusedError,
    ModelUnavailableError,
)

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
        except ImportError as exc:
            raise ModelConfigurationError(
                "The anthropic package is not installed; "
                "run: pip install -r requirements.txt"
            ) from exc

        self._sdk = anthropic
        self._model = model
        self._max_tokens = max_tokens
        self._effort = effort
        self._client = client

    def generate(self, request: ModelRequest) -> ModelResponse:
        output_config: dict[str, Any] = {"effort": self._effort}
        if request.response_schema is not None:
            output_config["format"] = {
                "type": "json_schema",
                "schema": request.response_schema,
            }

        sdk = self._sdk
        try:
            if self._client is None:
                self._client = sdk.Anthropic()

            # Streaming avoids HTTP timeouts on long answers. With fallbacks,
            # the API retries a safety refusal on another Claude model.
            with self._client.beta.messages.stream(
                model=self._model,
                max_tokens=self._max_tokens,
                system=request.system,
                messages=[
                    {"role": message.role, "content": message.content}
                    for message in request.messages
                ],
                output_config=output_config,
                cache_control={"type": "ephemeral"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                message = stream.get_final_message()
        except (
            sdk.AuthenticationError,
            sdk.PermissionDeniedError,
            sdk.NotFoundError,
        ) as exc:
            raise ModelConfigurationError(
                f"Claude rejected the credentials or model name: {exc}"
            ) from exc
        except (sdk.RateLimitError, sdk.APIConnectionError) as exc:
            raise ModelUnavailableError(f"Claude is unavailable: {exc}") from exc
        except sdk.APIStatusError as exc:
            if exc.status_code >= 500 or exc.type in TEMPORARY_ERROR_TYPES:
                raise ModelUnavailableError(
                    f"Claude is unavailable: {exc}"
                ) from exc
            raise ModelError(f"Claude rejected the request: {exc}") from exc
        except sdk.AnthropicError as exc:
            raise ModelError(f"Claude request failed: {exc}") from exc
        except TypeError as exc:
            # The SDK reports missing credentials as a plain TypeError.
            if "authentication" not in str(exc):
                raise
            raise ModelConfigurationError(
                "No Claude credentials found; set ANTHROPIC_API_KEY"
            ) from exc

        if message.stop_reason == "refusal":
            raise ModelRefusedError("Claude declined the request")
        if message.stop_reason is None:
            raise ModelUnavailableError("Claude's answer was interrupted")
        if message.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise ModelOutputTruncatedError(
                "The answer was cut off at the length limit "
                f"({message.stop_reason})"
            )
        if message.stop_reason == "schema_enforcement_failed":
            raise ModelOutputError(
                "The answer did not match the required JSON schema"
            )
        if message.stop_reason != "end_turn":
            raise ModelOutputError(
                f"The answer stopped early ({message.stop_reason})"
            )

        texts = [block.text for block in message.content if block.type == "text"]
        if not texts:
            raise ModelOutputError("The answer contained no text")

        usage = message.usage
        return ModelResponse(
            text="".join(texts),
            model=message.model,
            usage={
                "input_tokens": usage.input_tokens
                + (usage.cache_creation_input_tokens or 0)
                + (usage.cache_read_input_tokens or 0),
                "output_tokens": usage.output_tokens,
            },
        )
