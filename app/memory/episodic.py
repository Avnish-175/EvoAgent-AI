"""Episodic Memory interface for storing and querying task execution episodes (Phase 2+)."""

from abc import abstractmethod
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.memory.base import BaseMemoryStore, MemoryItem, MemoryQuery


class EpisodeRecord(BaseModel):
    """Structured representation of a completed task episode."""

    task_id: str
    session_id: str
    goal: str
    plan_summary: str
    outcome: str  # completed | failed | awaiting_approval
    evaluation_summary: Optional[str] = None
    reflection_notes: Dict[str, Any] = Field(default_factory=dict)


class EpisodicMemoryInterface(BaseMemoryStore):
    """Interface for episodic memory (implemented in Phase 2)."""

    @abstractmethod
    def record_episode(self, episode: EpisodeRecord) -> str:
        """Persist a structured task episode."""

    @abstractmethod
    def get_recent_episodes(
        self, session_id: Optional[str] = None, limit: int = 10
    ) -> List[EpisodeRecord]:
        """Return recent task episodes."""


class NullEpisodicMemory(EpisodicMemoryInterface):
    """Phase 1 placeholder implementation that does not fabricate stored episodes."""

    def store(self, item: MemoryItem) -> str:
        raise NotImplementedError("Episodic memory persistence is scheduled for Phase 2.")

    def retrieve(self, query: MemoryQuery) -> List[MemoryItem]:
        return []

    def clear(self, session_id: Optional[str] = None) -> int:
        return 0

    def record_episode(self, episode: EpisodeRecord) -> str:
        raise NotImplementedError("Episodic memory recording is scheduled for Phase 2.")

    def get_recent_episodes(
        self, session_id: Optional[str] = None, limit: int = 10
    ) -> List[EpisodeRecord]:
        return []
