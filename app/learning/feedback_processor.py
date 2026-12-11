"""Feedback Processing interface (Phase 2+)."""

from abc import ABC, abstractmethod
from typing import Optional

from pydantic import BaseModel


class ProcessedFeedbackSignal(BaseModel):
    """Normalized learning signal derived from user feedback."""

    task_id: str
    rating: int
    sentiment_score: float
    actionable_correction: Optional[str] = None


class FeedbackProcessorInterface(ABC):
    """Converts raw user feedback into structured learning signals."""

    @abstractmethod
    def process_feedback(
        self,
        task_id: str,
        rating: int,
        is_helpful: Optional[bool],
        comment: Optional[str],
        correction: Optional[str],
    ) -> ProcessedFeedbackSignal:
        """Analyze feedback and emit a normalized signal (not yet implemented)."""
