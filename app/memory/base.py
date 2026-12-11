"""Base data models and abstract interfaces for EvoAgent AI memory tiers."""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from pydantic import BaseModel, Field


class MemoryItem(BaseModel):
    """Canonical record stored across memory subsystems."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    memory_type: str  # working | episodic | semantic | procedural
    content: str
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    task_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MemoryQuery(BaseModel):
    """Query parameters for retrieving memory items."""

    query_text: str
    user_id: Optional[str] = None
    session_id: Optional[str] = None
    top_k: int = Field(default=5, ge=1, le=50)
    filters: Dict[str, Any] = Field(default_factory=dict)


class BaseMemoryStore(ABC):
    """Abstract interface implemented by all memory subsystems."""

    @abstractmethod
    def store(self, item: MemoryItem) -> str:
        """Persist a memory item and return its ID."""

    @abstractmethod
    def retrieve(self, query: MemoryQuery) -> List[MemoryItem]:
        """Retrieve relevant memory items for a query."""

    @abstractmethod
    def clear(self, session_id: Optional[str] = None) -> int:
        """Clear memory items (optionally scoped to a session). Returns count removed."""
