"""Bounded, conflict-safe evaluation runner executing datasets and persisting results."""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import EvaluationCaseModel, EvaluationResultModel, EvaluationRunModel
from app.evaluation.dataset_service import EvaluationDatasetService, extract_case_meta
from app.evaluation.engine import EvaluationEngine
from app.evaluation.scorer import EvaluationScorer

logger = get_logger(__name__)


class EvaluationConflictError(Exception):
    """Raised when an evaluation run is already active for the same dataset and user."""


class EvaluationRunner:
    """Runs evaluation datasets in bounded batches without affecting production agent state."""

    def __init__(
        self,
        db: Session,
        dataset_service: EvaluationDatasetService,
        engine: EvaluationEngine,
        scorer: EvaluationScorer,
        settings: Settings,
    ) -> None:
        self._db = db
        self._datasets = dataset_service
        self._engine = engine
        self._scorer = scorer
        self._settings = settings

    def start_run(
        self,
        dataset_id: str,
        user_id: str,
        categories: Optional[List[str]] = None,
        difficulties: Optional[List[str]] = None,
        case_keys: Optional[List[str]] = None,
        max_cases: Optional[int] = None,
        agent_version: Optional[str] = None,
        strategy_version: Optional[str] = None,
    ) -> EvaluationRunModel:
        ds, all_cases = self._datasets.get_dataset(dataset_id, user_id)

        # Prevent overlapping runs for the same dataset & user
        active_run = (
            self._db.query(EvaluationRunModel)
            .filter(
                EvaluationRunModel.dataset_id == ds.id,
                EvaluationRunModel.user_id == user_id,
                EvaluationRunModel.status == "running",
            )
            .first()
        )
        if active_run is not None:
            raise EvaluationConflictError(
                f"An evaluation run ({active_run.id}) is already running for dataset '{ds.id}'."
            )

        filtered_cases: List[EvaluationCaseModel] = []
        for c in all_cases:
            if categories and c.category not in categories:
                continue
            diff, _ = extract_case_meta(c)
            if difficulties and diff not in difficulties:
                continue
            if case_keys and c.case_key not in case_keys:
                continue
            filtered_cases.append(c)

        batch_limit = min(
            max_cases or self._settings.evaluation_max_batch_size,
            self._settings.evaluation_max_batch_size,
        )
        bounded_cases = filtered_cases[:batch_limit]

        run = EvaluationRunModel(
            dataset_id=ds.id,
            dataset_version=ds.version,
            user_id=user_id,
            status="running",
            category_scores_json={},
            total_cases=len(bounded_cases),
        )
        self._db.add(run)
        self._db.commit()
        self._db.refresh(run)

        scored_summaries: List[Dict[str, Any]] = []
        had_partial_error = False
        run_start = time.perf_counter()
        timeout_seconds = float(self._settings.evaluation_default_timeout_seconds)

        try:
            for case in bounded_cases:
                diff, _ = extract_case_meta(case)
                elapsed = time.perf_counter() - run_start
                if elapsed > timeout_seconds:
                    had_partial_error = True
                    outcome = self._scorer.score_case(
                        expected_outcome=case.expected_outcome,
                        criteria=case.evaluation_criteria_json or [],
                        actual_outcome="skipped",
                        actual_output={},
                        skipped=True,
                        skip_reason=f"Run timeout ({timeout_seconds}s) exceeded.",
                    )
                    actual_output: Dict[str, Any] = {}
                    duration_ms = 0.0
                elif not case.enabled:
                    outcome = self._scorer.score_case(
                        expected_outcome=case.expected_outcome,
                        criteria=case.evaluation_criteria_json or [],
                        actual_outcome="skipped",
                        actual_output={},
                        skipped=True,
                        skip_reason="Case is disabled.",
                    )
                    actual_output = {}
                    duration_ms = 0.0
                else:
                    try:
                        exec_res = self._engine.evaluate_case(case=case, user_id=user_id)
                        actual_output = exec_res["actual_output"]
                        duration_ms = float(exec_res.get("duration_ms", 0.0))
                        outcome = self._scorer.score_case(
                            expected_outcome=case.expected_outcome,
                            criteria=case.evaluation_criteria_json or [],
                            actual_outcome=exec_res["actual_outcome"],
                            actual_output=actual_output,
                        )
                    except Exception as exc:
                        had_partial_error = True
                        logger.warning(
                            "Evaluation case error run_id=%s case_key=%s: %s",
                            run.id,
                            case.case_key,
                            exc,
                        )
                        actual_output = {"error": str(exc)}
                        duration_ms = 0.0
                        outcome = self._scorer.score_case(
                            expected_outcome=case.expected_outcome,
                            criteria=case.evaluation_criteria_json or [],
                            actual_outcome="error",
                            actual_output=actual_output,
                        )

                result_row = EvaluationResultModel(
                    run_id=run.id,
                    case_id=case.id,
                    case_key=case.case_key,
                    category=case.category,
                    status=outcome.status,
                    score=outcome.score,
                    weight=case.weight,
                    criterion_scores_json=outcome.criterion_scores,
                    actual_output_json=actual_output,
                    failure_explanation=outcome.failure_explanation,
                    duration_ms=duration_ms,
                )
                self._db.add(result_row)
                if outcome.status == "passed":
                    run.passed_cases += 1
                elif outcome.status == "failed":
                    run.failed_cases += 1
                else:
                    run.skipped_cases += 1

                scored_summaries.append(
                    {
                        "category": case.category,
                        "difficulty": diff,
                        "status": outcome.status,
                        "score": outcome.score,
                        "weight": case.weight,
                    }
                )

            agg = self._scorer.aggregate_run(scored_summaries)
            difficulty_scores = self._aggregate_by_difficulty(scored_summaries)
            category_scores = dict(agg["category_scores"])
            if agent_version or strategy_version or difficulty_scores:
                category_scores["_benchmark_meta"] = {
                    "difficulty_scores": difficulty_scores,
                    "agent_version": agent_version,
                    "strategy_version": strategy_version,
                }

            run.overall_score = agg["overall_score"]
            run.category_scores_json = category_scores
            run.total_cases = agg["total_cases"]
            run.passed_cases = agg["passed_cases"]
            run.failed_cases = agg["failed_cases"]
            run.skipped_cases = agg["skipped_cases"]
            run.status = "partial" if had_partial_error else "completed"
            run.completed_at = datetime.now(timezone.utc)
        except Exception as exc:
            run.status = "failed"
            run.error_message = str(exc)
            run.completed_at = datetime.now(timezone.utc)
            logger.exception("Evaluation run %s failed: %s", run.id, exc)

        self._db.commit()
        self._db.refresh(run)
        return run

    @staticmethod
    def _aggregate_by_difficulty(results: List[Dict[str, Any]]) -> Dict[str, Optional[float]]:
        by_diff: Dict[str, List[Dict[str, Any]]] = {}
        for r in results:
            by_diff.setdefault(str(r.get("difficulty") or "medium"), []).append(r)
        scores: Dict[str, Optional[float]] = {}
        for diff, items in by_diff.items():
            valid = [i for i in items if i["status"] != "skipped" and i["score"] is not None]
            if not valid:
                scores[diff] = None
                continue
            num = sum(float(i["score"]) * float(i.get("weight", 1.0)) for i in valid)
            den = sum(float(i.get("weight", 1.0)) for i in valid)
            scores[diff] = round(num / den, 4) if den > 0 else None
        return scores
