"""Feedback Processor: normalizes persisted user ratings and corrections into learning signals."""

from abc import ABC, abstractmethod
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import EpisodicMemoryModel, FeedbackModel

logger = get_logger(__name__)


class ProcessedFeedbackSignal(BaseModel):
    """Normalized learning signal derived from user feedback."""

    task_id: str
    episode_id: Optional[str] = None
    rating: int
    sentiment_score: float = Field(ge=-1.0, le=1.0)
    polarity: str  # positive | negative | ambiguous
    confidence_score: float = Field(ge=0.0, le=1.0)
    actionable_correction: Optional[str] = None
    recurring_pattern_detected: bool = False
    is_sufficient_for_rule: bool = False
    evidence_references: List[str] = Field(default_factory=list)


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
        """Analyze feedback and emit a normalized learning signal."""


class PostgresFeedbackProcessor(FeedbackProcessorInterface):
    """PostgreSQL-backed Feedback Processor that avoids single-rating overgeneralization."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def process_feedback(
        self,
        task_id: str,
        rating: int,
        is_helpful: Optional[bool],
        comment: Optional[str],
        correction: Optional[str],
    ) -> ProcessedFeedbackSignal:
        episode = (
            self._db.query(EpisodicMemoryModel)
            .filter(EpisodicMemoryModel.task_id == task_id)
            .first()
        )

        # Normalize rating (1..5) to [-1.0, 1.0]
        base_sentiment = (rating - 3) / 2.0
        if is_helpful is True and base_sentiment == 0.0:
            base_sentiment = 0.25
        elif is_helpful is False and base_sentiment == 0.0:
            base_sentiment = -0.25

        if base_sentiment >= 0.4:
            polarity = "positive"
        elif base_sentiment <= -0.4:
            polarity = "negative"
        else:
            polarity = "ambiguous"

        # Bounded lookback to detect recurring corrections or dissatisfaction
        recent_feedback = (
            self._db.query(FeedbackModel)
            .order_by(desc(FeedbackModel.created_at))
            .limit(30)
            .all()
        )
        negative_count = sum(1 for f in recent_feedback if f.rating <= 2)
        correction_count = sum(
            1 for f in recent_feedback if f.correction and f.correction.strip()
        )
        recurring_pattern = (negative_count >= 3) or (correction_count >= 2)

        # Never treat a single rating as proof of a general rule
        evidence_refs = [f"task:{task_id}"]
        if episode:
            evidence_refs.append(f"episode:{episode.id}")

        similar_polarity_count = sum(
            1
            for f in recent_feedback
            if (polarity == "positive" and f.rating >= 4)
            or (polarity == "negative" and f.rating <= 2)
        )
        is_sufficient = similar_polarity_count >= 2
        confidence = min(0.95, 0.25 + (0.15 * min(similar_polarity_count, 4)))

        return ProcessedFeedbackSignal(
            task_id=task_id,
            episode_id=episode.id if episode else None,
            rating=rating,
            sentiment_score=round(base_sentiment, 3),
            polarity=polarity,
            confidence_score=round(confidence, 3),
            actionable_correction=correction.strip() if correction and correction.strip() else None,
            recurring_pattern_detected=recurring_pattern,
            is_sufficient_for_rule=is_sufficient,
            evidence_references=evidence_refs,
        )

    def summarize_recent_feedback(self, limit: int = 30) -> Dict[str, int]:
        """Return bounded feedback polarity counts."""
        rows = (
            self._db.query(FeedbackModel)
            .order_by(desc(FeedbackModel.created_at))
            .limit(limit)
            .all()
        )
        return {
            "total": len(rows),
            "positive": sum(1 for r in rows if r.rating >= 4),
            "negative": sum(1 for r in rows if r.rating <= 2),
            "ambiguous": sum(1 for r in rows if r.rating == 3),
        }

    def detect_repeated_corrections(self, limit: int = 30) -> List[Dict[str, object]]:
        """Group recurring user corrections across bounded recent feedback."""
        rows = (
            self._db.query(FeedbackModel)
            .filter(FeedbackModel.correction.isnot(None))
            .order_by(desc(FeedbackModel.created_at))
            .limit(limit)
            .all()
        )
        grouped: Dict[str, List[str]] = {}
        for r in rows:
            text = (r.correction or "").strip()
            if not text:
                continue
            key = text.lower()
            grouped.setdefault(key, []).append(r.task_id)

        return [
            {"correction": text, "count": len(task_ids), "task_ids": task_ids[:5]}
            for text, task_ids in grouped.items()
            if len(task_ids) >= 2
        ]
