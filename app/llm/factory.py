"""Factory for instantiating the configured LLM provider."""

from typing import Optional

from app.core.config import Settings, get_settings
from app.llm.base import BaseLLMProvider, LLMProviderError
from app.llm.ollama_client import OllamaClient


def get_llm_provider(
    settings: Optional[Settings] = None,
    model_override: Optional[str] = None,
) -> BaseLLMProvider:
    """Create an LLM provider instance based on application settings."""
    cfg = settings or get_settings()
    provider = cfg.llm_provider.lower().strip()

    if provider == "ollama":
        return OllamaClient(
            base_url=cfg.ollama_base_url,
            model=model_override or cfg.ollama_model,
            timeout_seconds=cfg.ollama_timeout_seconds,
            temperature=cfg.ollama_temperature,
            num_ctx=cfg.ollama_num_ctx,
            num_thread=cfg.ollama_num_thread,
        )

    raise LLMProviderError(f"Unsupported LLM provider: '{cfg.llm_provider}'")
