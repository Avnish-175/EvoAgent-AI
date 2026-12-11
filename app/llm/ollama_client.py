"""Ollama HTTP client configured for CPU-only local inference with retries and pooled HTTP."""

import time
from typing import Any, Dict, List, Optional

import httpx

from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMMessage, LLMProviderError, LLMResponse

logger = get_logger(__name__)

_TRANSIENT_HTTP_CODES = {502, 503, 504}


class OllamaClient(BaseLLMProvider):
    """Ollama REST API client implementing BaseLLMProvider."""

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "qwen2.5:1.5b",
        timeout_seconds: float = 120.0,
        temperature: float = 0.2,
        num_ctx: int = 4096,
        num_thread: int = 4,
        num_predict: int = 512,
        max_retries: int = 2,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._temperature = temperature
        self._num_ctx = num_ctx
        self._num_thread = num_thread
        self._num_predict = num_predict
        self._max_retries = max_retries
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds, connect=10.0),
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
        )

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

    def close(self) -> None:
        self._client.close()

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        messages: List[LLMMessage] = []
        if system_prompt:
            messages.append(LLMMessage(role="system", content=system_prompt))
        messages.append(LLMMessage(role="user", content=prompt))
        return self.chat(messages=messages, temperature=temperature, json_mode=json_mode)

    def chat(
        self,
        messages: List[LLMMessage],
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        payload: Dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "keep_alive": "5m",  # Avoid repeated model reloads on 8 GB RAM hardware
            "options": {
                "temperature": self._temperature if temperature is None else temperature,
                "num_ctx": self._num_ctx,
                "num_thread": self._num_thread,
                "num_predict": self._num_predict,
                "num_gpu": 0,  # Enforce CPU-only processing
            },
        }
        if json_mode:
            payload["format"] = "json"

        url = f"{self._base_url}/api/chat"
        last_exc: Optional[Exception] = None

        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(url, json=payload)
                if response.status_code == 404:
                    raise LLMProviderError(
                        f"Model '{self._model}' is not available in Ollama at {self._base_url}."
                    )
                if response.status_code in _TRANSIENT_HTTP_CODES and attempt < self._max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                response.raise_for_status()
                try:
                    data = response.json()
                except ValueError as json_exc:
                    raise LLMProviderError(
                        "Ollama returned malformed non-JSON response."
                    ) from json_exc
                break
            except LLMProviderError:
                raise
            except httpx.TimeoutException as exc:
                last_exc = exc
                logger.warning(
                    "Ollama request timed out (attempt %s/%s, timeout=%.1fs)",
                    attempt + 1,
                    self._max_retries + 1,
                    self._timeout,
                )
                if attempt < self._max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise LLMProviderError(
                    f"Ollama request timed out after {self._timeout}s."
                ) from exc
            except httpx.HTTPStatusError as exc:
                logger.error("Ollama HTTP error %s", exc.response.status_code)
                raise LLMProviderError(
                    f"Ollama returned HTTP {exc.response.status_code}."
                ) from exc
            except httpx.RequestError as exc:
                last_exc = exc
                logger.warning(
                    "Ollama connection error (attempt %s/%s) at %s",
                    attempt + 1,
                    self._max_retries + 1,
                    self._base_url,
                )
                if attempt < self._max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise LLMProviderError(
                    f"Cannot reach Ollama at {self._base_url}. Ensure Ollama is running."
                ) from exc
        else:
            raise LLMProviderError(f"Ollama request failed: {last_exc}")

        if not isinstance(data, dict):
            raise LLMProviderError("Ollama returned unexpected JSON structure.")

        message_obj = data.get("message") or {}
        if not isinstance(message_obj, dict):
            raise LLMProviderError("Ollama response missing 'message' object.")

        content = message_obj.get("content", "")
        if not isinstance(content, str) or not content.strip():
            raise LLMProviderError("Ollama returned an empty response.")

        return LLMResponse(
            content=content.strip(),
            model=data.get("model", self._model),
            provider=self.provider_name,
            raw_metadata={
                "total_duration": data.get("total_duration"),
                "eval_count": data.get("eval_count"),
                "prompt_eval_count": data.get("prompt_eval_count"),
            },
        )

    def health_check(self) -> Dict[str, Any]:
        """Check whether Ollama is reachable and whether the configured model is pulled."""
        try:
            resp = self._client.get(f"{self._base_url}/api/tags", timeout=5.0)
            resp.raise_for_status()
            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", [])]
            model_ready = any(
                m == self._model or m.startswith(f"{self._model}:") for m in models
            )
            return {
                "reachable": True,
                "provider": self.provider_name,
                "configured_model": self._model,
                "model_available": model_ready,
                "available_models": models,
            }
        except Exception as exc:
            logger.warning("Ollama health check failed: %s", exc)
            return {
                "reachable": False,
                "provider": self.provider_name,
                "configured_model": self._model,
                "model_available": False,
                "error": str(exc),
            }
