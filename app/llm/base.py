"""Abstract LLM provider interface so models and backends can be swapped cleanly."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


class LLMProviderError(Exception):
    """Raised when an LLM provider request fails."""


@dataclass(frozen=True)
class LLMMessage:
    """Standardized chat message."""

    role: str  # system | user | assistant
    content: str


@dataclass(frozen=True)
class LLMResponse:
    """Standardized response from an LLM provider."""

    content: str
    model: str
    provider: str
    raw_metadata: Dict[str, Any] = field(default_factory=dict)


class BaseLLMProvider(ABC):
    """Abstract base class for all LLM providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return provider identifier (e.g., 'ollama')."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Return active model name."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        """Generate a completion from a single prompt."""

    @abstractmethod
    def chat(
        self,
        messages: List[LLMMessage],
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        """Generate a response from a multi-turn message list."""

    @abstractmethod
    def health_check(self) -> Dict[str, Any]:
        """Check connectivity and model availability."""
