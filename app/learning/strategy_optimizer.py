"""Strategy Optimization interface (Phase 2+): versioned planning/execution tuning."""

from abc import ABC, abstractmethod
from typing import List

from app.learning.base import LearningArtifactVersion


class StrategyOptimizerInterface(ABC):
    """Optimizes high-level planning strategies in a versioned, reversible manner."""

    @abstractmethod
    def optimize_strategy(
        self, strategy_key: str, recent_task_ids: List[str]
    ) -> LearningArtifactVersion:
        """Compute a new versioned strategy configuration (not yet implemented)."""

    @abstractmethod
    def rollback_strategy(self, version_id: str, reason: str) -> bool:
        """Revert a strategy version to its parent version (not yet implemented)."""
