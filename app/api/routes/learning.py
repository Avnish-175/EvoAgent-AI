"""Learning Center overview endpoints (feedback history, versioned learning records, Phase 2+ interfaces)."""

from typing import Any, Dict

from fastapi import APIRouter, Depends
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import FeedbackModel, LearningVersionModel
from app.db.session import get_db

router = APIRouter(prefix="/learning", tags=["Learning"])


@router.get("/overview")
def get_learning_overview(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Return persisted feedback, learning versions, and Phase 2+ learning module status."""
    feedback_rows = (
        db.query(FeedbackModel)
        .order_by(desc(FeedbackModel.created_at))
        .limit(25)
        .all()
    )
    version_rows = (
        db.query(LearningVersionModel)
        .order_by(desc(LearningVersionModel.created_at))
        .limit(25)
        .all()
    )

    return {
        "feedback_history": [
            {
                "id": f.id,
                "task_id": f.task_id,
                "rating": f.rating,
                "is_helpful": f.is_helpful,
                "comment": f.comment,
                "correction": f.correction,
                "created_at": f.created_at,
            }
            for f in feedback_rows
        ],
        "learning_versions": [
            {
                "id": v.id,
                "artifact_type": v.artifact_type,
                "artifact_key": v.artifact_key,
                "version": v.version,
                "parent_version_id": v.parent_version_id,
                "confidence_score": v.confidence_score,
                "is_active": v.is_active,
                "rollback_reason": v.rollback_reason,
                "created_at": v.created_at,
            }
            for v in version_rows
        ],
        "subsystems": {
            "feedback_processor": {
                "status": "interface_ready",
                "interface": "FeedbackProcessorInterface",
                "description": "Normalizes user ratings and corrections into learning signals (Phase 2+).",
            },
            "experience_evaluator": {
                "status": "interface_ready",
                "interface": "ExperienceEvaluatorInterface",
                "description": "Scores completed task episodes for learning eligibility (Phase 2+).",
            },
            "skill_learner": {
                "status": "interface_ready",
                "interface": "SkillLearnerInterface",
                "description": "Proposes versioned, reversible skill updates without source modification (Phase 2+).",
            },
            "strategy_optimizer": {
                "status": "interface_ready",
                "interface": "StrategyOptimizerInterface",
                "description": "Optimizes planning/execution strategies with rollback support (Phase 2+).",
            },
        },
    }
