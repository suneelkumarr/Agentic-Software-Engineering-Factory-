from dataclasses import dataclass
from decimal import Decimal
import json
import logging
import os
import time
from typing import Any, Callable, Sequence
import urllib.error
import urllib.request

from app.models.base import CostBound, LanguageModel, ModelRequest, ModelResponse
from app.models.errors import (
    ModelConfigurationError,
    ModelError,
    ModelOutputError,
    ModelOutputTruncatedError,
    ModelRefusedError,
    ModelUnavailableError,
)

DEFAULT_OPENAI_COMPATIBLE_BASE_URL = "https://api.hcnsec.cn/v1"
DEFAULT_OPENAI_COMPATIBLE_MODEL = "auto"
DEFAULT_FALLBACK_BASE_URL = "https://freemodel.in/v1"
DEFAULT_FALLBACK_MODEL = "deepseek-v4.1-flash-1017"
DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_NVIDIA_MODEL = "nvidia/nemotron-3.5-decision-8b"
DEFAULT_INPUT_USD_PER_MILLION = Decimal("0.50")
DEFAULT_OUTPUT_USD_PER_MILLION = Decimal("2.00")
_ONE_MILLION = Decimal(1_000_000)
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FallbackEndpoint:
    base_url: str
    api_key: str
    model: str
    input_usd_per_million: Decimal | float | str | None = None
    output_usd_per_million: Decimal | float | str | None = None


class OpenAICompatibleModel(LanguageModel):
    """OpenAI-compatible chat completions provider over standard-library HTTP."""

    def __init__(
        self,
        model: str = DEFAULT_OPENAI_COMPATIBLE_MODEL,
        base_url: str = DEFAULT_OPENAI_COMPATIBLE_BASE_URL,
        api_key: str | None = None,
        max_tokens: int = 32_768,
        input_usd_per_million: Decimal | float | str | None = None,
        output_usd_per_million: Decimal | float | str | None = None,
        timeout_seconds: float | None = None,
        transport: Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]] | None = None,
        fallback_base_url: str | None = None,
        fallback_api_key: str | None = None,
        fallback_model: str | None = None,
        fallbacks: Sequence[FallbackEndpoint] = (),
    ) -> None:
        resolved_key = (
            api_key.strip()
            if api_key is not None
            else os.getenv("OPENAI_API_KEY", "").strip()
        )
        if not resolved_key:
            raise ModelConfigurationError(
                "No API key found; set OPENAI_API_KEY"
            )

        self._endpoint = self._normalize_endpoint(base_url)
        self._model = model.strip() or DEFAULT_OPENAI_COMPATIBLE_MODEL
        self._api_key = resolved_key

        self._max_tokens = max_tokens
        self._input_per_token = self._parse_rate(
            input_usd_per_million
            if input_usd_per_million is not None
            else os.getenv("OPENAI_INPUT_USD_PER_M"),
            DEFAULT_INPUT_USD_PER_MILLION,
        ) / _ONE_MILLION
        self._output_per_token = self._parse_rate(
            output_usd_per_million
            if output_usd_per_million is not None
            else os.getenv("OPENAI_OUTPUT_USD_PER_M"),
            DEFAULT_OUTPUT_USD_PER_MILLION,
        ) / _ONE_MILLION

        self._fallbacks: list[tuple[str, str, str, Decimal, Decimal]] = []

        fb_key = (
            fallback_api_key.strip()
            if fallback_api_key is not None
            else os.getenv("FREEMODEL_API_KEY", "").strip()
        )
        fb_base = (
            fallback_base_url.strip()
            if fallback_base_url is not None
            else os.getenv("FREEMODEL_BASE_URL", DEFAULT_FALLBACK_BASE_URL).strip()
        )
        fb_model = (
            fallback_model.strip()
            if fallback_model is not None
            else os.getenv("FREEMODEL_MODEL", DEFAULT_FALLBACK_MODEL).strip()
        )
        if fb_key and fb_base:
            self._fallbacks.append(
                (
                    self._normalize_endpoint(fb_base),
                    fb_key,
                    fb_model or DEFAULT_FALLBACK_MODEL,
                    self._parse_rate(
                        os.getenv("FREEMODEL_INPUT_USD_PER_M"),
                        DEFAULT_INPUT_USD_PER_MILLION,
                    )
                    / _ONE_MILLION,
                    self._parse_rate(
                        os.getenv("FREEMODEL_OUTPUT_USD_PER_M"),
                        DEFAULT_OUTPUT_USD_PER_MILLION,
                    )
                    / _ONE_MILLION,
                )
            )

        for entry in fallbacks:
            if entry.api_key.strip() and entry.base_url.strip():
                self._fallbacks.append(
                    (
                        self._normalize_endpoint(entry.base_url),
                        entry.api_key.strip(),
                        entry.model.strip() or DEFAULT_OPENAI_COMPATIBLE_MODEL,
                        self._parse_rate(
                            entry.input_usd_per_million,
                            DEFAULT_INPUT_USD_PER_MILLION,
                        )
                        / _ONE_MILLION,
                        self._parse_rate(
                            entry.output_usd_per_million,
                            DEFAULT_OUTPUT_USD_PER_MILLION,
                        )
                        / _ONE_MILLION,
                    )
                )

        if not fallbacks:
            nv_key = os.getenv("NVIDIA_API_KEY", "").strip()
            nv_base = os.getenv("NVIDIA_BASE_URL", DEFAULT_NVIDIA_BASE_URL).strip()
            nv_model = os.getenv("NVIDIA_MODEL", DEFAULT_NVIDIA_MODEL).strip()
            if nv_key and nv_base:
                self._fallbacks.append(
                    (
                        self._normalize_endpoint(nv_base),
                        nv_key,
                        nv_model or DEFAULT_NVIDIA_MODEL,
                        self._parse_rate(
                            os.getenv("NVIDIA_INPUT_USD_PER_M"),
                            DEFAULT_INPUT_USD_PER_MILLION,
                        )
                        / _ONE_MILLION,
                        self._parse_rate(
                            os.getenv("NVIDIA_OUTPUT_USD_PER_M"),
                            DEFAULT_OUTPUT_USD_PER_MILLION,
                        )
                        / _ONE_MILLION,
                    )
                )
        resolved_timeout = (
            float(timeout_seconds)
            if timeout_seconds is not None
            else float(os.getenv("OPENAI_TIMEOUT_SECONDS", "45"))
        )
        self._timeout_seconds = resolved_timeout
        self._transport = transport or self._default_transport

    @staticmethod
    def _normalize_endpoint(base_url: str) -> str:
        cleaned_base = base_url.strip().rstrip("/")
        if not cleaned_base:
            raise ModelConfigurationError("base_url cannot be empty")
        return (
            cleaned_base
            if cleaned_base.endswith("/chat/completions")
            else f"{cleaned_base}/chat/completions"
        )

    @staticmethod
    def _parse_rate(
        value: Decimal | float | str | None,
        default: Decimal,
    ) -> Decimal:
        if value is None or (isinstance(value, str) and not value.strip()):
            return default
        rate = Decimal(str(value))
        if rate <= 0:
            raise ModelConfigurationError("Model token price must be positive")
        return rate

    def cost_bound(self, request: ModelRequest) -> CostBound:
        total_chars = len(request.system) + sum(
            len(msg.content) for msg in request.messages
        )
        # Conservative upper bound: ~1 token per 2 chars + 256 framing tokens.
        estimated_input_tokens = max(1, (total_chars // 2) + 256)
        max_output = (
            min(self._max_tokens, request.max_output_tokens)
            if request.max_output_tokens is not None
            else self._max_tokens
        )
        # Reserve against the most expensive configured endpoint (primary or fallback).
        max_input_rate = max(
            [self._input_per_token, *(fb[3] for fb in self._fallbacks)]
        )
        max_output_rate = max(
            [self._output_per_token, *(fb[4] for fb in self._fallbacks)]
        )
        return CostBound(
            input_usd=max_input_rate * estimated_input_tokens,
            usd_per_output_token=max_output_rate,
            max_output_tokens=max_output,
        )

    @staticmethod
    def _default_transport(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code in (401, 403, 404):
                raise ModelConfigurationError(
                    f"Provider rejected credentials or model ({exc.code}): {detail}"
                ) from exc
            if exc.code == 429 or exc.code >= 500:
                raise ModelUnavailableError(
                    f"Provider unavailable ({exc.code}): {detail}"
                ) from exc
            raise ModelError(
                f"Provider rejected request ({exc.code}): {detail}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ModelUnavailableError(
                f"Provider connection failed: {exc}"
            ) from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ModelOutputError(
                f"Provider returned invalid JSON: {exc}"
            ) from exc

        if not isinstance(data, dict):
            raise ModelOutputError("Provider response must be a JSON object")
        return data

    def _call_endpoint(
        self,
        endpoint: str,
        api_key: str,
        model_name: str,
        request: ModelRequest,
        messages: list[dict[str, str]],
        input_per_token: Decimal | None = None,
        output_per_token: Decimal | None = None,
    ) -> ModelResponse:
        request_messages = list(messages)
        if request.response_schema is not None:
            schema_instruction = (
                "Return ONLY a valid JSON object matching this JSON Schema "
                "(no markdown code fences or extra prose):\n"
                + json.dumps(request.response_schema)
            )
            if request_messages and request_messages[0]["role"] == "system":
                request_messages[0] = {
                    "role": "system",
                    "content": f"{request_messages[0]['content']}\n\n{schema_instruction}",
                }
            else:
                request_messages.insert(
                    0,
                    {"role": "system", "content": schema_instruction},
                )

        payload: dict[str, Any] = {
            "model": model_name,
            "messages": request_messages,
            "max_tokens": (
                min(self._max_tokens, request.max_output_tokens)
                if request.max_output_tokens is not None
                else self._max_tokens
            ),
        }
        if request.response_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "response",
                    "strict": True,
                    "schema": request.response_schema,
                },
            }

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        try:
            data = self._transport(
                endpoint,
                headers,
                payload,
                self._timeout_seconds,
            )
        except ModelError as exc:
            if (
                "response_format" not in payload
                or isinstance(exc, (ModelUnavailableError, ModelConfigurationError))
            ):
                raise
            # Some OpenAI-compatible endpoints reject response_format=json_schema.
            payload.pop("response_format")
            data = self._transport(
                endpoint,
                headers,
                payload,
                self._timeout_seconds,
            )

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelOutputError("Provider response contained no choices")

        choice = choices[0]
        finish_reason = choice.get("finish_reason")
        if finish_reason == "content_filter":
            raise ModelRefusedError("Provider declined the request")
        if finish_reason == "length":
            raise ModelOutputTruncatedError(
                "The answer was cut off at the length limit (length)"
            )

        message = choice.get("message") or {}
        text = message.get("content")
        if not isinstance(text, str) or not text:
            raise ModelOutputError("Provider response contained no text")

        if request.response_schema is not None:
            stripped = text.strip()
            if stripped.startswith("```"):
                lines = stripped.splitlines()
                if len(lines) >= 2 and lines[-1].strip() == "```":
                    text = "\n".join(lines[1:-1]).strip()

        raw_usage = data.get("usage") or {}
        usage: dict[str, int] = {}
        if isinstance(raw_usage.get("prompt_tokens"), int):
            usage["input_tokens"] = raw_usage["prompt_tokens"]
        if isinstance(raw_usage.get("completion_tokens"), int):
            usage["output_tokens"] = raw_usage["completion_tokens"]

        in_rate = (
            input_per_token
            if input_per_token is not None
            else self._input_per_token
        )
        out_rate = (
            output_per_token
            if output_per_token is not None
            else self._output_per_token
        )
        cost_usd: Decimal | None = None
        if "input_tokens" in usage and "output_tokens" in usage:
            cost_usd = (
                in_rate * usage["input_tokens"]
                + out_rate * usage["output_tokens"]
            )

        return ModelResponse(
            text=text,
            model=str(data.get("model") or model_name),
            usage=usage,
            cost_usd=cost_usd,
        )

    def generate(self, request: ModelRequest) -> ModelResponse:
        messages: list[dict[str, str]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages.extend(
            {"role": msg.role, "content": msg.content}
            for msg in request.messages
        )

        candidates = [
            (
                self._endpoint,
                self._api_key,
                self._model,
                self._input_per_token,
                self._output_per_token,
            ),
            *self._fallbacks,
        ]
        last_exc: Exception | None = None
        for endpoint, key, model_name, in_rate, out_rate in candidates:
            started = time.perf_counter()
            logger.info("Calling %s (model=%s)", endpoint, model_name)
            try:
                response = self._call_endpoint(
                    endpoint,
                    key,
                    model_name,
                    request,
                    messages,
                    input_per_token=in_rate,
                    output_per_token=out_rate,
                )
                logger.info(
                    "Model %s responded in %.2fs",
                    response.model,
                    time.perf_counter() - started,
                )
                return response
            except (
                ModelUnavailableError,
                ModelConfigurationError,
                ModelOutputError,
            ) as exc:
                logger.warning(
                    "Endpoint %s failed after %.2fs (%s: %s)",
                    endpoint,
                    time.perf_counter() - started,
                    type(exc).__name__,
                    exc,
                )
                last_exc = exc

        assert last_exc is not None
        raise last_exc
