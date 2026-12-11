"""Experience Evaluator: assesses task episodes for validated learning eligibility."""

from abc import ABC, abstractmethod
from typing import List, Optional

from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import EpisodicMemoryModel, FeedbackModel, TaskModel

logger = get_logger(__name__)


class ExperienceScore(BaseModel):
    """Aggregated quality assessment of a completed or failed task episode."""

    task_id: str
    episode_id: Optional[str] = None
    outcome_score: float = Field(ge=0.0, le=1.0)
    efficiency_score: float = Field(ge=0.0, le=1.0)
    confidence_score: float = Field(ge=0.0, le=1.0)
    evidence_strength: str  # weak | moderate | strong
    is_validated_for_learning: bool = False
    failure_pattern_detected: Optional[str] = None
    reusable_insights: List[str] = Field(default_factory=list)


class ExperienceEvaluatorInterface(ABC):
    """Evaluates historical task episodes to identify candidate improvements."""

    @abstractmethod
    def evaluate_experience(self, task_id: str) -> ExperienceScore:
        """Score an execution episode for learning eligibility."""


class PostgresExperienceEvaluator(ExperienceEvaluatorInterface):
    """Evaluates task outcomes, reflections, and feedback before allowing skill proposals."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def evaluate_experience(self, task_id: str) -> ExperienceScore:
        task = self._db.query(TaskModel).filter(TaskModel.id == task_id).first()
        episode = (
            self._db.query(EpisodicMemoryModel)
            .filter(EpisodicMemoryModel.task_id == task_id)
            .first()
        )
        feedback_rows = (
            self._db.query(FeedbackModel)
            .filter(FeedbackModel.task_id == task_id)
            .order_by(desc(FeedbackModel.created_at))
            .limit(10)
            .all()
        )

        if not task:
            return ExperienceScore(
                task_id=task_id,
                outcome_score=0.0,
                efficiency_score=0.0,
                confidence_score=0.0,
                evidence_strength="weak",
                is_validated_for_learning=False,
                failure_pattern_detected="Task record not found.",
            )

        eval_json = task.evaluation_json or {}
        refl_json = task.reflection_json or {}
        plan_steps = task.plan_json or []

        eval_succeeded = bool(eval_json.get("task_succeeded", False))
        eval_conf = float(eval_json.get("confidence", 0.5))

        # Completed status alone does NOT guarantee reusable success
        has_negative_feedback = any(f.rating <= 2 for f in feedback_rows)
        has_positive_feedback = any(f.rating >= 4 for f in feedback_rows)

        if task.status == "completed" and eval_succeeded and not has_negative_feedback:
            outcome_score = min(1.0, max(0.6, eval_conf))
        elif task.status == "completed" and has_negative_feedback:
            outcome_score = 0.35
        else:
            outcome_score = 0.1

        step_count = max(len(plan_steps), 1)
        efficiency_score = round(max(0.2, min(1.0, 1.0 - ((step_count - 1) * 0.12))), 3)

        # Detect recurring failures across bounded recent failed episodes
        failure_pattern: Optional[str] = None
        if task.status == "failed" or has_negative_feedback:
            recent_failed = (
                self._db.query(EpisodicMemoryModel)
                .filter(EpisodicMemoryModel.outcome == "failed")
                .order_by(desc(EpisodicMemoryModel.updated_at))
                .limit(20)
                .all()
            )
            if len(recent_failed) >= 2:
                failure_pattern = (
                    f"Recurring failure pattern observed across {len(recent_failed)} recent failed episodes."
                )

        insights: List[str] = []
        for note in (refl_json.get("what_worked") or [])[:3]:
            insights.append(str(note))
        for note in (refl_json.get("improvement_notes") or [])[:2]:
            insights.append(str(note))

        is_validated = (
            task.status == "completed"
            and eval_succeeded
            and not has_negative_feedback
            and eval_conf >= 0.6
        )

        if is_validated and has_positive_feedback:
            strength = "strong"
            confidence = round(min(0.95, (eval_conf + 0.2)), 3)
        elif is_validated:
            strength = "moderate"
            confidence = round(eval_conf, 3)
        else:
            strength = "weak"
            confidence = round(min(0.45, eval_conf), 3)

        return ExperienceScore(
            task_id=task_id,
            episode_id=episode.id if episode else None,
            outcome_score=round(outcome_score, 3),
            efficiency_score=efficiency_score,
            confidence_score=confidence,
            evidence_strength=strength,
            is_validated_for_learning=is_validated,
            failure_pattern_detected=failure_pattern,
            reusable_insights=insights,
        )
