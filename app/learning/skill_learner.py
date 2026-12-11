"""Skill Learning interface (Phase 2+): versioned and reversible skill updates."""

from abc import ABC, abstractmethod
from typing import Optional

from app.learning.base import LearningArtifactVersion


class SkillLearnerInterface(ABC):
    """Derives and versions reusable skills without modifying agent source code."""

    @abstractmethod
    def propose_skill_update(
        self, skill_key: str, evidence_task_id: str
    ) -> Optional[LearningArtifactVersion]:
        """Propose a new versioned skill artifact (not yet implemented)."""

    @abstractmethod
    def rollback_skill(self, version_id: str, reason: str) -> bool:
        """Revert a skill version to its parent version (not yet implemented)."""
