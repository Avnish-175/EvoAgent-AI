"""Benchmark dataset listing, version inspection, and run comparison service."""

from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.db.models import EvaluationCaseModel, EvaluationDatasetModel, EvaluationResultModel, EvaluationRunModel
from app.evaluation.benchmark_datasets import ensure_builtin_benchmarks
from app.evaluation.dataset_service import (
    EvaluationDatasetService,
    extract_case_meta,
    is_builtin_dataset,
)
from app.evaluation.report_service import EvaluationReportService
from app.schemas.evaluation import (
    BENCHMARK_DIFFICULTIES,
    BenchmarkCaseDelta,
    BenchmarkComparisonResponse,
    BenchmarkRunSummary,
    BenchmarkScoreDelta,
    DatasetVersionSummary,
)


def extract_run_meta(run: EvaluationRunModel) -> Tuple[Dict[str, Optional[float]], Dict[str, Optional[float]], Optional[str], Optional[str]]:
    """Separate pure category scores from embedded benchmark metadata on EvaluationRunModel."""
    raw = dict(run.category_scores_json or {})
    meta = raw.pop("_benchmark_meta", None) or {}
    diff_scores = dict(meta.get("difficulty_scores") or {})
    agent_version = meta.get("agent_version")
    strategy_version = meta.get("strategy_version")
    return raw, diff_scores, agent_version, strategy_version


class BenchmarkService:
    """High-level service for built-in/custom benchmark datasets, versions, and run comparisons."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._datasets = EvaluationDatasetService(db=db)
        self._reports = EvaluationReportService(db=db)

    def list_datasets(
        self,
        user_id: str,
        limit: int = 50,
        offset: int = 0,
        include_inactive: bool = False,
        dataset_type: Optional[str] = None,
    ) -> List[EvaluationDatasetModel]:
        ensure_builtin_benchmarks(self._db, fallback_user_id=user_id)
        rows = self._datasets.list_datasets(
            user_id=user_id,
            limit=limit,
            offset=offset,
            include_inactive=include_inactive,
        )
        if dataset_type == "builtin":
            return [ds for ds in rows if is_builtin_dataset(ds)]
        if dataset_type == "custom":
            return [ds for ds in rows if not is_builtin_dataset(ds)]
        return rows

    def get_dataset_versions(self, dataset_id: str, user_id: str) -> List[DatasetVersionSummary]:
        versions = self._datasets.get_dataset_versions(dataset_id=dataset_id, user_id=user_id)
        return [
            DatasetVersionSummary(
                id=v.id,
                name=v.name,
                version=v.version,
                is_active=v.is_active,
                is_global=v.is_global,
                is_builtin=is_builtin_dataset(v),
                case_count=len(v.cases or []),
                created_at=v.created_at,
                updated_at=v.updated_at,
            )
            for v in versions
        ]

    def compare_runs(
        self,
        baseline_run_id: str,
        candidate_run_id: str,
        user_id: str,
    ) -> BenchmarkComparisonResponse:
        base_run, base_results = self._reports.get_run_details(baseline_run_id, user_id)
        cand_run, cand_results = self._reports.get_run_details(candidate_run_id, user_id)

        base_ds = self._db.query(EvaluationDatasetModel).filter(EvaluationDatasetModel.id == base_run.dataset_id).first()
        cand_ds = self._db.query(EvaluationDatasetModel).filter(EvaluationDatasetModel.id == cand_run.dataset_id).first()
        base_ds_name = base_ds.name if base_ds else base_run.dataset_id
        cand_ds_name = cand_ds.name if cand_ds else cand_run.dataset_id

        base_cats, base_diffs, base_agent_v, base_strat_v = extract_run_meta(base_run)
        cand_cats, cand_diffs, cand_agent_v, cand_strat_v = extract_run_meta(cand_run)

        base_map = {r.case_key: r for r in base_results}
        cand_map = {r.case_key: r for r in cand_results}
        base_keys: Set[str] = set(base_map.keys())
        cand_keys: Set[str] = set(cand_map.keys())
        overlap_keys = base_keys & cand_keys

        # Map case_id -> difficulty for both runs
        case_ids = {r.case_id for r in base_results} | {r.case_id for r in cand_results}
        case_diff_map: Dict[str, str] = {}
        if case_ids:
            cases = self._db.query(EvaluationCaseModel).filter(EvaluationCaseModel.id.in_(list(case_ids))).all()
            for c in cases:
                diff, _ = extract_case_meta(c)
                case_diff_map[c.id] = diff

        if not base_diffs:
            base_diffs = self._compute_difficulty_scores(base_results, case_diff_map)
        if not cand_diffs:
            cand_diffs = self._compute_difficulty_scores(cand_results, case_diff_map)

        reasons: List[str] = []
        same_family = base_ds_name == cand_ds_name
        same_version = (base_run.dataset_id == cand_run.dataset_id) and (
            base_run.dataset_version == cand_run.dataset_version
        )
        same_case_set = base_keys == cand_keys and len(base_keys) > 0
        both_finished = base_run.status in ("completed", "partial") and cand_run.status in ("completed", "partial")

        if not same_family:
            reasons.append(f"Runs use different datasets ('{base_ds_name}' vs '{cand_ds_name}').")
        if not same_version:
            reasons.append(
                f"Dataset versions differ (v{base_run.dataset_version} vs v{cand_run.dataset_version})."
            )
        if not same_case_set:
            reasons.append("Evaluated case subsets differ (filters or batch limits do not match).")
        if not both_finished:
            reasons.append(f"Both runs must be completed/partial (got '{base_run.status}' and '{cand_run.status}').")
        if base_run.overall_score is None or cand_run.overall_score is None:
            reasons.append("One or both runs have no valid scored cases.")

        comparable = same_family and same_version and same_case_set and both_finished and (
            base_run.overall_score is not None and cand_run.overall_score is not None
        )
        if comparable:
            comparability_status = "comparable"
        elif same_family and len(overlap_keys) > 0:
            comparability_status = "partially_comparable"
        else:
            comparability_status = "not_comparable"

        overall_delta: Optional[float] = None
        if base_run.overall_score is not None and cand_run.overall_score is not None:
            overall_delta = round(float(cand_run.overall_score) - float(base_run.overall_score), 4)

        if not comparable or overall_delta is None:
            verdict = "inconclusive"
        elif overall_delta > 0.0001:
            verdict = "improved"
        elif overall_delta < -0.0001:
            verdict = "regressed"
        else:
            verdict = "unchanged"

        all_cats = sorted(set(base_cats.keys()) | set(cand_cats.keys()))
        category_deltas = [
            BenchmarkScoreDelta(
                key=cat,
                baseline_score=base_cats.get(cat),
                candidate_score=cand_cats.get(cat),
                delta=(
                    round(float(cand_cats[cat]) - float(base_cats[cat]), 4)
                    if base_cats.get(cat) is not None and cand_cats.get(cat) is not None
                    else None
                ),
            )
            for cat in all_cats
        ]

        difficulty_deltas = [
            BenchmarkScoreDelta(
                key=diff,
                baseline_score=base_diffs.get(diff),
                candidate_score=cand_diffs.get(diff),
                delta=(
                    round(float(cand_diffs[diff]) - float(base_diffs[diff]), 4)
                    if base_diffs.get(diff) is not None and cand_diffs.get(diff) is not None
                    else None
                ),
            )
            for diff in BENCHMARK_DIFFICULTIES
            if diff in base_diffs or diff in cand_diffs
        ]

        newly_failing: List[BenchmarkCaseDelta] = []
        newly_passing: List[BenchmarkCaseDelta] = []
        for key in sorted(overlap_keys):
            b = base_map[key]
            c = cand_map[key]
            diff = case_diff_map.get(c.case_id) or case_diff_map.get(b.case_id) or "medium"
            if b.status == "passed" and c.status == "failed":
                newly_failing.append(
                    BenchmarkCaseDelta(
                        case_key=key,
                        category=c.category,
                        difficulty=diff,
                        baseline_status=b.status,
                        candidate_status=c.status,
                        baseline_score=b.score,
                        candidate_score=c.score,
                        failure_explanation=c.failure_explanation,
                    )
                )
            elif b.status == "failed" and c.status == "passed":
                newly_passing.append(
                    BenchmarkCaseDelta(
                        case_key=key,
                        category=c.category,
                        difficulty=diff,
                        baseline_status=b.status,
                        candidate_status=c.status,
                        baseline_score=b.score,
                        candidate_score=c.score,
                        failure_explanation=c.failure_explanation,
                    )
                )

        return BenchmarkComparisonResponse(
            comparable=comparable,
            comparability_status=comparability_status,
            comparability_reasons=reasons,
            verdict=verdict,
            baseline=BenchmarkRunSummary(
                run_id=base_run.id,
                dataset_id=base_run.dataset_id,
                dataset_name=base_ds_name,
                dataset_version=base_run.dataset_version,
                status=base_run.status,
                overall_score=base_run.overall_score,
                total_cases=base_run.total_cases,
                passed_cases=base_run.passed_cases,
                failed_cases=base_run.failed_cases,
                skipped_cases=base_run.skipped_cases,
                agent_version=base_agent_v,
                strategy_version=base_strat_v,
                started_at=base_run.started_at,
                completed_at=base_run.completed_at,
            ),
            candidate=BenchmarkRunSummary(
                run_id=cand_run.id,
                dataset_id=cand_run.dataset_id,
                dataset_name=cand_ds_name,
                dataset_version=cand_run.dataset_version,
                status=cand_run.status,
                overall_score=cand_run.overall_score,
                total_cases=cand_run.total_cases,
                passed_cases=cand_run.passed_cases,
                failed_cases=cand_run.failed_cases,
                skipped_cases=cand_run.skipped_cases,
                agent_version=cand_agent_v,
                strategy_version=cand_strat_v,
                started_at=cand_run.started_at,
                completed_at=cand_run.completed_at,
            ),
            overall_score_delta=overall_delta,
            category_deltas=category_deltas,
            difficulty_deltas=difficulty_deltas,
            newly_failing_cases=newly_failing,
            newly_passing_cases=newly_passing,
        )

    @staticmethod
    def _compute_difficulty_scores(
        results: List[EvaluationResultModel],
        case_diff_map: Dict[str, str],
    ) -> Dict[str, Optional[float]]:
        buckets: Dict[str, List[EvaluationResultModel]] = {}
        for r in results:
            diff = case_diff_map.get(r.case_id, "medium")
            buckets.setdefault(diff, []).append(r)
        out: Dict[str, Optional[float]] = {}
        for diff, items in buckets.items():
            valid = [i for i in items if i.status != "skipped" and i.score is not None]
            if not valid:
                out[diff] = None
                continue
            num = sum(float(i.score) * float(i.weight) for i in valid if i.score is not None)
            den = sum(float(i.weight) for i in valid)
            out[diff] = round(num / den, 4) if den > 0 else None
        return out
