"""Factory for instantiating and reusing configured LLM provider clients."""

from functools import lru_cache
from typing import Optional

from app.core.config import Settings, get_settings
from app.llm.base import BaseLLMProvider, LLMProviderError
from app.llm.ollama_client import OllamaClient


@lru_cache(maxsize=8)
def _cached_ollama_client(
    base_url: str,
    model: str,
    timeout_seconds: float,
    temperature: float,
    num_ctx: int,
    num_thread: int,
    num_predict: int,
    max_retries: int,
) -> OllamaClient:
    """Reuse pooled httpx.Client connections per Ollama (base_url, model) configuration."""
    return OllamaClient(
        base_url=base_url,
        model=model,
        timeout_seconds=timeout_seconds,
        temperature=temperature,
        num_ctx=num_ctx,
        num_thread=num_thread,
        num_predict=num_predict,
        max_retries=max_retries,
    )


def get_llm_provider(
    settings: Optional[Settings] = None,
    model_override: Optional[str] = None,
) -> BaseLLMProvider:
    """Create or reuse an LLM provider instance based on application settings."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower().strip()

    if provider == "ollama":
        return _cached_ollama_client(
            base_url=cfg.ollama_base_url,
            model=model_override or cfg.ollama_model,
            timeout_seconds=cfg.ollama_timeout_seconds,
            temperature=cfg.ollama_temperature,
            num_ctx=cfg.ollama_num_ctx,
            num_thread=cfg.ollama_num_thread,
            num_predict=cfg.ollama_num_predict,
            max_retries=cfg.ollama_max_retries,
        )

    raise LLMProviderError(f"Unsupported LLM provider: '{cfg.llm_provider}'")
