"""Procedural Memory interface for reusable action patterns and workflows (Phase 2+)."""

from abc import abstractmethod
from typing import List, Optional

from pydantic import BaseModel, Field

from app.memory.base import BaseMemoryStore, MemoryItem, MemoryQuery


class ProcedureTemplate(BaseModel):
    """Versioned reusable procedure learned from successful task patterns."""

    procedure_key: str
    version: int = 1
    description: str
    steps_template: List[str] = Field(default_factory=list)
    success_rate: float = 0.0
    is_active: bool = True


class ProceduralMemoryInterface(BaseMemoryStore):
    """Interface for procedural memory (implemented in Phase 2+)."""

    @abstractmethod
    def register_procedure(self, procedure: ProcedureTemplate) -> str:
        """Store a new versioned procedure."""

    @abstractmethod
    def find_matching_procedures(self, goal: str, limit: int = 3) -> List[ProcedureTemplate]:
        """Find reusable procedures relevant to a goal."""


class NullProceduralMemory(ProceduralMemoryInterface):
    """Phase 1 placeholder implementation."""

    def store(self, item: MemoryItem) -> str:
        raise NotImplementedError("Procedural memory persistence is scheduled for Phase 2.")

    def retrieve(self, query: MemoryQuery) -> List[MemoryItem]:
        return []

    def clear(self, session_id: Optional[str] = None) -> int:
        return 0

    def register_procedure(self, procedure: ProcedureTemplate) -> str:
        raise NotImplementedError("Procedural memory registration is scheduled for Phase 2.")

    def find_matching_procedures(self, goal: str, limit: int = 3) -> List[ProcedureTemplate]:
        return []
