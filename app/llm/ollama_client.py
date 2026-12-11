"""Ollama HTTP client configured for CPU-only local inference (default: qwen2.5:1.5b)."""

from typing import Any, Dict, List, Optional

import httpx

from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMMessage, LLMProviderError, LLMResponse

logger = get_logger(__name__)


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
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._temperature = temperature
        self._num_ctx = num_ctx
        self._num_thread = num_thread

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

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
            "options": {
                "temperature": self._temperature if temperature is None else temperature,
                "num_ctx": self._num_ctx,
                "num_thread": self._num_thread,
                "num_gpu": 0,  # Enforce CPU-only processing
            },
        }
        if json_mode:
            payload["format"] = "json"

        url = f"{self._base_url}/api/chat"
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException as exc:
            logger.error("Ollama request timed out after %.1fs: %s", self._timeout, exc)
            raise LLMProviderError(
                f"Ollama request timed out after {self._timeout}s."
            ) from exc
        except httpx.HTTPStatusError as exc:
            logger.error(
                "Ollama HTTP error %s: %s", exc.response.status_code, exc.response.text
            )
            raise LLMProviderError(
                f"Ollama returned HTTP {exc.response.status_code}: {exc.response.text}"
            ) from exc
        except httpx.RequestError as exc:
            logger.error("Failed to connect to Ollama at %s: %s", self._base_url, exc)
            raise LLMProviderError(
                f"Cannot reach Ollama at {self._base_url}. Ensure Ollama is running."
            ) from exc

        message_obj = data.get("message") or {}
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
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(f"{self._base_url}/api/tags")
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
