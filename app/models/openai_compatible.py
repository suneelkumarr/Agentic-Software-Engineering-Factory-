import json
import os
from typing import Any, Callable
import urllib.error
import urllib.request

from app.models.base import LanguageModel, ModelRequest, ModelResponse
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


class OpenAICompatibleModel(LanguageModel):
    """OpenAI-compatible chat completions provider over standard-library HTTP."""

    def __init__(
        self,
        model: str = DEFAULT_OPENAI_COMPATIBLE_MODEL,
        base_url: str = DEFAULT_OPENAI_COMPATIBLE_BASE_URL,
        api_key: str | None = None,
        timeout_seconds: float = 120.0,
        transport: Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]] | None = None,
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

        cleaned_base = base_url.strip().rstrip("/")
        if not cleaned_base:
            raise ModelConfigurationError("base_url cannot be empty")

        self._endpoint = (
            cleaned_base
            if cleaned_base.endswith("/chat/completions")
            else f"{cleaned_base}/chat/completions"
        )
        self._model = model.strip() or DEFAULT_OPENAI_COMPATIBLE_MODEL
        self._api_key = resolved_key
        self._timeout_seconds = timeout_seconds
        self._transport = transport or self._default_transport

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

    def generate(self, request: ModelRequest) -> ModelResponse:
        messages: list[dict[str, str]] = []
        if request.system:
            messages.append({"role": "system", "content": request.system})
        messages.extend(
            {"role": msg.role, "content": msg.content}
            for msg in request.messages
        )

        payload: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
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
            "Authorization": f"Bearer {self._api_key}",
        }
        data = self._transport(
            self._endpoint,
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

        raw_usage = data.get("usage") or {}
        usage: dict[str, int] = {}
        if isinstance(raw_usage.get("prompt_tokens"), int):
            usage["input_tokens"] = raw_usage["prompt_tokens"]
        if isinstance(raw_usage.get("completion_tokens"), int):
            usage["output_tokens"] = raw_usage["completion_tokens"]

        return ModelResponse(
            text=text,
            model=str(data.get("model") or self._model),
            usage=usage,
        )
