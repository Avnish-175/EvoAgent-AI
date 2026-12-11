"""User-scoped evaluation run reporting and aggregate metrics."""

from typing import Dict, List, Optional, Tuple

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import EvaluationResultModel, EvaluationRunModel
from app.schemas.evaluation import EVALUATION_CATEGORIES, EvaluationMetricsResponse


class EvaluationRunNotFoundError(Exception):
    """Raised when an evaluation run is not found for the authenticated user."""


class EvaluationReportService:
    """Provides read-only access to evaluation runs, detailed results, and aggregate metrics."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def list_runs(
        self,
        user_id: str,
        limit: int = 25,
        offset: int = 0,
    ) -> List[EvaluationRunModel]:
        return (
            self._db.query(EvaluationRunModel)
            .filter(EvaluationRunModel.user_id == user_id)
            .order_by(desc(EvaluationRunModel.started_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

    def get_run_details(
        self,
        run_id: str,
        user_id: str,
    ) -> Tuple[EvaluationRunModel, List[EvaluationResultModel]]:
        run = (
            self._db.query(EvaluationRunModel)
            .filter(
                EvaluationRunModel.id == run_id,
                EvaluationRunModel.user_id == user_id,
            )
            .first()
        )
        if run is None:
            raise EvaluationRunNotFoundError(f"Evaluation run '{run_id}' not found.")

        results = (
            self._db.query(EvaluationResultModel)
            .filter(EvaluationResultModel.run_id == run.id)
            .order_by(EvaluationResultModel.category, EvaluationResultModel.case_key)
            .all()
        )
        return run, results

    def get_metrics(self, user_id: str, limit: int = 50) -> EvaluationMetricsResponse:
        runs = (
            self._db.query(EvaluationRunModel)
            .filter(EvaluationRunModel.user_id == user_id)
            .order_by(desc(EvaluationRunModel.started_at))
            .limit(limit)
            .all()
        )
        completed = [r for r in runs if r.status in ("completed", "partial")]
        valid_scores = [r.overall_score for r in completed if r.overall_score is not None]
        avg_overall = round(sum(valid_scores) / len(valid_scores), 4) if valid_scores else None

        cat_buckets: Dict[str, List[float]] = {cat: [] for cat in EVALUATION_CATEGORIES}
        for r in completed:
            for cat, score in (r.category_scores_json or {}).items():
                if score is not None and cat in cat_buckets:
                    cat_buckets[cat].append(float(score))

        cat_avgs: Dict[str, Optional[float]] = {
            cat: round(sum(vals) / len(vals), 4) if vals else None
            for cat, vals in cat_buckets.items()
        }

        return EvaluationMetricsResponse(
            total_runs=len(runs),
            completed_runs=len(completed),
            average_overall_score=avg_overall,
            category_average_scores=cat_avgs,
            total_passed_cases=sum(r.passed_cases for r in runs),
            total_failed_cases=sum(r.failed_cases for r in runs),
            total_skipped_cases=sum(r.skipped_cases for r in runs),
        )
