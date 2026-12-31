import http.client
import json
import os
from typing import Any, Callable
import urllib.error
import urllib.request

from app.models.errors import (
    ModelConfigurationError,
    ModelError,
    ModelOutputError,
    ModelUnavailableError,
)

DEFAULT_SYSTEMONE_URL = "https://integrate.api.nvidia.com/v1/systemone"
DEFAULT_SYSTEMONE_MODEL = "nvidia/nemotron-3.5-decision-8b"


class NvidiaSystemOneClient:
    """Client for NVIDIA SystemOne decision/safety evaluation endpoint."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_SYSTEMONE_MODEL,
        endpoint: str = DEFAULT_SYSTEMONE_URL,
        timeout_seconds: float = 30.0,
        transport: Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]] | None = None,
    ) -> None:
        resolved_key = (
            api_key.strip()
            if api_key is not None
            else os.getenv("NVIDIA_API_KEY", "").strip()
        )
        if not resolved_key:
            raise ModelConfigurationError(
                "No NVIDIA API key found; set NVIDIA_API_KEY"
            )
        self._api_key = resolved_key
        self._model = model
        self._endpoint = endpoint
        self._timeout_seconds = timeout_seconds
        self._transport = transport or self._default_transport

    @staticmethod
    def _default_transport(
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code in (401, 403, 404):
                raise ModelConfigurationError(
                    f"NVIDIA SystemOne auth/model error ({exc.code}): {detail}"
                ) from exc
            if exc.code == 429 or exc.code >= 500:
                raise ModelUnavailableError(
                    f"NVIDIA SystemOne unavailable ({exc.code}): {detail}"
                ) from exc
            raise ModelError(
                f"NVIDIA SystemOne request failed ({exc.code}): {detail}"
            ) from exc
        except (OSError, http.client.HTTPException) as exc:
            raise ModelUnavailableError(
                f"NVIDIA SystemOne connection failed: {exc}"
            ) from exc

        try:
            return json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise ModelOutputError(
                f"NVIDIA SystemOne returned invalid JSON: {exc}"
            ) from exc

    def evaluate(
        self,
        state: str,
        questions: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {
            "model": self._model,
            "state": state,
            "questions": questions,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        }
        return self._transport(
            self._endpoint,
            headers,
            payload,
            self._timeout_seconds,
        )
