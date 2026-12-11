"""Phase 9.3 Regression Detection, Run Compatibility, Comparative Reports, and Historical Trends."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import (
    AuditLogModel,
    EvaluationCaseModel,
    EvaluationDatasetModel,
    EvaluationRunModel,
)
from app.evaluation.benchmark_service import BenchmarkService, extract_run_meta
from app.evaluation.dataset_service import extract_case_meta
from app.evaluation.report_service import EvaluationReportService
from app.schemas.evaluation import (
    BENCHMARK_DIFFICULTIES,
    BenchmarkRunSummary,
    BenchmarkScoreDelta,
    CategoryTrendPoint,
    EvaluationTrendsResponse,
    RegressionCaseComparison,
    RegressionFrequencySummary,
    RegressionReportResponse,
    RegressionReportSummary,
    TrendRunPoint,
    VersionChangeEvent,
    VersionComparisonSummary,
)

REGRESSION_EVENT_TYPE = "regression_report"


class RegressionReportNotFoundError(Exception):
    """Raised when a regression report is not found for the authenticated user."""


class RegressionService:
    """Detects regressions across compatible runs, persists comparative reports, and tracks trends."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._reports = EvaluationReportService(db=db)

    @staticmethod
    def _clean_expected_behavior(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        cleaned = dict(raw or {})
        cleaned.pop("_benchmark_meta", None)
        return cleaned

    def compare_runs(
        self,
        baseline_run_id: str,
        candidate_run_id: str,
        user_id: str,
        persist: bool = True,
    ) -> RegressionReportResponse:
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

        case_ids = {r.case_id for r in base_results} | {r.case_id for r in cand_results}
        case_by_id: Dict[str, EvaluationCaseModel] = {}
        case_diff_map: Dict[str, str] = {}
        if case_ids:
            for c in self._db.query(EvaluationCaseModel).filter(EvaluationCaseModel.id.in_(list(case_ids))).all():
                case_by_id[c.id] = c
                case_diff_map[c.id] = extract_case_meta(c)[0]

        if not base_diffs:
            base_diffs = BenchmarkService._compute_difficulty_scores(base_results, case_diff_map)
        if not cand_diffs:
            cand_diffs = BenchmarkService._compute_difficulty_scores(cand_results, case_diff_map)

        # Compatibility validation across all 5 dimensions
        reasons: List[str] = []
        same_family = base_ds_name == cand_ds_name
        same_version = (base_run.dataset_id == cand_run.dataset_id) and (
            base_run.dataset_version == cand_run.dataset_version
        )
        same_case_set = base_keys == cand_keys and len(base_keys) > 0
        both_finished = base_run.status in ("completed", "partial") and cand_run.status in ("completed", "partial")

        if not same_family:
            reasons.append(f"Dataset identity differs ('{base_ds_name}' vs '{cand_ds_name}').")
        if not same_version:
            reasons.append(f"Dataset versions differ (v{base_run.dataset_version} vs v{cand_run.dataset_version}).")
        if not same_case_set:
            reasons.append("Case IDs / evaluated case sets differ (filters or batch limits do not match).")
        if not both_finished:
            reasons.append(f"Both runs must be completed/partial (got '{base_run.status}' and '{cand_run.status}').")
        if base_run.overall_score is None or cand_run.overall_score is None:
            reasons.append("One or both runs have no valid scored cases.")

        # Validate per-case category, difficulty, scoring criteria, and expected behavior
        metadata_mismatch_keys: List[str] = []
        for key in sorted(overlap_keys):
            b_res = base_map[key]
            c_res = cand_map[key]
            b_case = case_by_id.get(b_res.case_id)
            c_case = case_by_id.get(c_res.case_id)
            b_diff = case_diff_map.get(b_res.case_id, "medium")
            c_diff = case_diff_map.get(c_res.case_id, "medium")
            if b_res.category != c_res.category or b_diff != c_diff:
                metadata_mismatch_keys.append(key)
                continue
            if b_case is not None and c_case is not None:
                if (
                    b_case.expected_outcome != c_case.expected_outcome
                    or (b_case.evaluation_criteria_json or []) != (c_case.evaluation_criteria_json or [])
                    or self._clean_expected_behavior(b_case.expected_behavior_json)
                    != self._clean_expected_behavior(c_case.expected_behavior_json)
                ):
                    metadata_mismatch_keys.append(key)

        if metadata_mismatch_keys:
            reasons.append(
                f"Scoring criteria, category, difficulty, or expected behavior changed for cases: {', '.join(metadata_mismatch_keys[:5])}."
            )

        comparable = (
            same_family
            and same_version
            and same_case_set
            and both_finished
            and not metadata_mismatch_keys
            and base_run.overall_score is not None
            and cand_run.overall_score is not None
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

        case_comparisons: List[RegressionCaseComparison] = []
        newly_failing: List[RegressionCaseComparison] = []
        newly_passing: List[RegressionCaseComparison] = []
        regressed_cases: List[RegressionCaseComparison] = []
        recovered_cases: List[RegressionCaseComparison] = []
        unchanged_count = 0
        inconclusive_count = 0

        for key in sorted(base_keys | cand_keys):
            b = base_map.get(key)
            c = cand_map.get(key)
            ref = c or b
            diff = case_diff_map.get(ref.case_id, "medium") if ref else "medium"
            b_status = b.status if b else None
            c_status = c.status if c else None
            b_score = b.score if b else None
            c_score = c.score if c else None
            s_delta = (
                round(float(c_score) - float(b_score), 4)
                if b_score is not None and c_score is not None
                else None
            )

            # Never classify skipped, missing, invalid, or non-comparable cases as regressions
            if (
                not comparable
                or b is None
                or c is None
                or b_status == "skipped"
                or c_status == "skipped"
                or b_score is None
                or c_score is None
            ):
                classification = "inconclusive"
                inconclusive_count += 1
            elif b_status == "passed" and c_status == "failed":
                classification = "newly_failing"
            elif b_status == "failed" and c_status == "passed":
                classification = "newly_passing"
            elif s_delta is not None and s_delta < -0.0001:
                classification = "regression"
            elif s_delta is not None and s_delta > 0.0001:
                classification = "improvement"
            else:
                classification = "unchanged"
                unchanged_count += 1

            item = RegressionCaseComparison(
                case_key=key,
                category=ref.category if ref else "unknown",
                difficulty=diff,
                classification=classification,
                baseline_status=b_status,
                candidate_status=c_status,
                baseline_score=b_score,
                candidate_score=c_score,
                score_delta=s_delta,
                failure_explanation=c.failure_explanation if c else None,
            )
            case_comparisons.append(item)
            if classification == "newly_failing":
                newly_failing.append(item)
                regressed_cases.append(item)
            elif classification == "newly_passing":
                newly_passing.append(item)
                recovered_cases.append(item)
            elif classification == "regression":
                regressed_cases.append(item)
            elif classification == "improvement":
                recovered_cases.append(item)

        if not comparable or overall_delta is None:
            verdict = "inconclusive"
        elif regressed_cases or overall_delta < -0.0001:
            verdict = "regression"
        elif recovered_cases or overall_delta > 0.0001:
            verdict = "improvement"
        else:
            verdict = "unchanged"

        version_comparison = VersionComparisonSummary(
            baseline_agent_version=base_agent_v,
            candidate_agent_version=cand_agent_v,
            baseline_strategy_version=base_strat_v,
            candidate_strategy_version=cand_strat_v,
            agent_version_changed=(base_agent_v != cand_agent_v),
            strategy_version_changed=(base_strat_v != cand_strat_v),
        )

        now = datetime.now(timezone.utc)
        report = RegressionReportResponse(
            report_id=None,
            created_at=now,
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
            version_comparison=version_comparison,
            overall_score_delta=overall_delta,
            category_deltas=category_deltas,
            difficulty_deltas=difficulty_deltas,
            newly_failing_cases=newly_failing,
            newly_passing_cases=newly_passing,
            regressed_cases=regressed_cases,
            recovered_cases=recovered_cases,
            unchanged_count=unchanged_count,
            inconclusive_count=inconclusive_count,
            case_comparisons=case_comparisons,
        )

        if persist:
            audit_row = AuditLogModel(
                actor_user_id=user_id,
                event_type=REGRESSION_EVENT_TYPE,
                resource_type="evaluation_run",
                resource_id=cand_run.id,
                action=verdict,
                outcome="failure" if verdict == "regression" else "success",
                correlation_id=base_run.id,
                metadata_json=report.model_dump(mode="json"),
            )
            self._db.add(audit_row)
            self._db.commit()
            self._db.refresh(audit_row)
            report.report_id = audit_row.id
            report.created_at = audit_row.created_at

        return report

    def list_reports(
        self,
        user_id: str,
        limit: int = 25,
        offset: int = 0,
    ) -> List[RegressionReportSummary]:
        rows = (
            self._db.query(AuditLogModel)
            .filter(
                AuditLogModel.actor_user_id == user_id,
                AuditLogModel.event_type == REGRESSION_EVENT_TYPE,
            )
            .order_by(desc(AuditLogModel.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )
        summaries: List[RegressionReportSummary] = []
        for row in rows:
            meta = row.metadata_json or {}
            base = meta.get("baseline") or {}
            cand = meta.get("candidate") or {}
            summaries.append(
                RegressionReportSummary(
                    report_id=row.id,
                    baseline_run_id=str(base.get("run_id") or row.correlation_id or ""),
                    candidate_run_id=str(cand.get("run_id") or row.resource_id or ""),
                    dataset_name=str(cand.get("dataset_name") or base.get("dataset_name") or ""),
                    dataset_version=int(cand.get("dataset_version") or base.get("dataset_version") or 1),
                    comparable=bool(meta.get("comparable", False)),
                    comparability_status=meta.get("comparability_status", "not_comparable"),
                    verdict=meta.get("verdict", row.action or "inconclusive"),
                    overall_score_delta=meta.get("overall_score_delta"),
                    regressed_count=len(meta.get("regressed_cases") or []),
                    recovered_count=len(meta.get("recovered_cases") or []),
                    newly_failing_count=len(meta.get("newly_failing_cases") or []),
                    newly_passing_count=len(meta.get("newly_passing_cases") or []),
                    created_at=row.created_at,
                )
            )
        return summaries

    def get_report(self, report_id: str, user_id: str) -> RegressionReportResponse:
        row = (
            self._db.query(AuditLogModel)
            .filter(
                AuditLogModel.id == report_id,
                AuditLogModel.actor_user_id == user_id,
                AuditLogModel.event_type == REGRESSION_EVENT_TYPE,
            )
            .first()
        )
        if row is None:
            raise RegressionReportNotFoundError(f"Regression report '{report_id}' not found.")
        payload = dict(row.metadata_json or {})
        payload["report_id"] = row.id
        payload["created_at"] = row.created_at
        return RegressionReportResponse(**payload)

    def get_trends(
        self,
        user_id: str,
        dataset_id: Optional[str] = None,
        limit: int = 30,
    ) -> EvaluationTrendsResponse:
        q = self._db.query(EvaluationRunModel).filter(EvaluationRunModel.user_id == user_id)
        if dataset_id:
            q = q.filter(EvaluationRunModel.dataset_id == dataset_id)
        runs_desc = q.order_by(desc(EvaluationRunModel.started_at)).limit(limit).all()
        runs = list(reversed(runs_desc))

        ds_ids = {r.dataset_id for r in runs}
        ds_names: Dict[str, str] = {}
        if ds_ids:
            for ds in self._db.query(EvaluationDatasetModel).filter(EvaluationDatasetModel.id.in_(list(ds_ids))).all():
                ds_names[ds.id] = ds.name

        score_timeline: List[TrendRunPoint] = []
        category_trends: Dict[str, List[CategoryTrendPoint]] = {}
        difficulty_trends: Dict[str, List[CategoryTrendPoint]] = {}
        version_changes: List[VersionChangeEvent] = []

        prev_agent_v: Optional[str] = None
        prev_strat_v: Optional[str] = None
        completed_count = 0

        for idx, run in enumerate(runs):
            if run.status in ("completed", "partial"):
                completed_count += 1
            cat_scores, diff_scores, agent_v, strat_v = extract_run_meta(run)
            score_timeline.append(
                TrendRunPoint(
                    run_id=run.id,
                    dataset_id=run.dataset_id,
                    dataset_name=ds_names.get(run.dataset_id, run.dataset_id),
                    dataset_version=run.dataset_version,
                    status=run.status,
                    overall_score=run.overall_score,
                    category_scores=cat_scores,
                    difficulty_scores=diff_scores,
                    passed_cases=run.passed_cases,
                    failed_cases=run.failed_cases,
                    skipped_cases=run.skipped_cases,
                    agent_version=agent_v,
                    strategy_version=strat_v,
                    started_at=run.started_at,
                )
            )
            for cat, val in cat_scores.items():
                category_trends.setdefault(cat, []).append(
                    CategoryTrendPoint(run_id=run.id, score=val, started_at=run.started_at)
                )
            for diff, val in diff_scores.items():
                difficulty_trends.setdefault(diff, []).append(
                    CategoryTrendPoint(run_id=run.id, score=val, started_at=run.started_at)
                )
            if idx > 0 and (agent_v != prev_agent_v or strat_v != prev_strat_v):
                if agent_v is not None or strat_v is not None or prev_agent_v is not None or prev_strat_v is not None:
                    version_changes.append(
                        VersionChangeEvent(
                            run_id=run.id,
                            previous_agent_version=prev_agent_v,
                            agent_version=agent_v,
                            previous_strategy_version=prev_strat_v,
                            strategy_version=strat_v,
                            overall_score=run.overall_score,
                            started_at=run.started_at,
                        )
                    )
            prev_agent_v = agent_v
            prev_strat_v = strat_v

        report_rows = (
            self._db.query(AuditLogModel)
            .filter(
                AuditLogModel.actor_user_id == user_id,
                AuditLogModel.event_type == REGRESSION_EVENT_TYPE,
            )
            .order_by(desc(AuditLogModel.created_at))
            .limit(100)
            .all()
        )
        total_reports = len(report_rows)
        reg_count = sum(1 for r in report_rows if (r.metadata_json or {}).get("verdict") == "regression")
        imp_count = sum(1 for r in report_rows if (r.metadata_json or {}).get("verdict") == "improvement")
        unc_count = sum(1 for r in report_rows if (r.metadata_json or {}).get("verdict") == "unchanged")
        inc_count = sum(1 for r in report_rows if (r.metadata_json or {}).get("verdict") == "inconclusive")

        freq = RegressionFrequencySummary(
            total_reports=total_reports,
            regression_count=reg_count,
            improvement_count=imp_count,
            unchanged_count=unc_count,
            inconclusive_count=inc_count,
            regression_rate=round(reg_count / total_reports, 4) if total_reports > 0 else 0.0,
            improvement_rate=round(imp_count / total_reports, 4) if total_reports > 0 else 0.0,
        )

        return EvaluationTrendsResponse(
            total_runs=len(runs),
            completed_runs=completed_count,
            score_timeline=score_timeline,
            category_trends=category_trends,
            difficulty_trends=difficulty_trends,
            regression_frequency=freq,
            version_changes=version_changes,
        )
