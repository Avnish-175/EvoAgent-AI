"""Phase 9.4 Bounded Performance & Resource Benchmarking Service."""

import csv
import ctypes
import io
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.agent.planner import TaskPlanner
from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import AuditLogModel, BackgroundJobModel, TaskModel
from app.evaluation.engine import _DeterministicEvalLLM
from app.llm.base import BaseLLMProvider
from app.memory.retriever import _keyword_score, _tokens
from app.schemas.evaluation import (
    ExecutionCounters,
    LLMUsageSummary,
    LatencyStats,
    PerformanceBenchmarkRunResponse,
    PerformanceBenchmarkStartRequest,
    PerformanceComparisonResponse,
    PerformanceTrendPoint,
    PerformanceTrendsResponse,
    ResourceSnapshot,
    StageDurationsMs,
)
from app.tools.registry import ToolRegistry
from app.workflows.workflow_schema import WorkflowDefinitionSchema, validate_workflow_definition

PERF_EVENT_TYPE = "performance_benchmark_run"
DEFAULT_LATENCY_WARN_MS = 2000.0
DEFAULT_MEMORY_WARN_MB = 2048.0


class PerformanceRunNotFoundError(Exception):
    """Raised when a performance benchmark run is not found for the authenticated user."""


def _read_process_memory_mb() -> Tuple[Optional[float], Optional[float]]:
    """Safely read current RSS and peak RSS in MiB using stdlib only; returns (None, None) if unsupported."""
    try:
        if sys.platform == "win32":
            class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                rss_mb = round(counters.WorkingSetSize / (1024 * 1024), 2)
                peak_mb = round(counters.PeakWorkingSetSize / (1024 * 1024), 2)
                return rss_mb, peak_mb
            return None, None

        import resource  # POSIX only

        usage = resource.getrusage(resource.RUSAGE_SELF)
        # macOS reports ru_maxrss in bytes; Linux reports in kilobytes
        divisor = (1024 * 1024) if sys.platform == "darwin" else 1024.0
        peak_mb = round(float(usage.ru_maxrss) / divisor, 2)
        rss_mb: Optional[float] = None
        statm_path = f"/proc/{os.getpid()}/statm"
        if os.path.exists(statm_path):
            with open(statm_path, "r", encoding="utf-8") as fh:
                parts = fh.read().split()
                if len(parts) >= 2:
                    rss_pages = int(parts[1])
                    page_size = os.sysconf("SC_PAGE_SIZE")
                    rss_mb = round((rss_pages * page_size) / (1024 * 1024), 2)
        return rss_mb or peak_mb, peak_mb
    except Exception:
        return None, None


class PerformanceBenchmarkService:
    """Executes bounded performance benchmarks and compares compatible runs without mutating strategies."""

    def __init__(
        self,
        db: Session,
        tool_registry: ToolRegistry,
        safety_policy: SafetyPolicy,
        settings: Settings,
        llm_provider: Optional[BaseLLMProvider] = None,
    ) -> None:
        self._db = db
        self._tools = tool_registry
        self._safety = safety_policy
        self._settings = settings
        self._llm = llm_provider

    def run_benchmark(
        self,
        user_id: str,
        payload: PerformanceBenchmarkStartRequest,
    ) -> PerformanceBenchmarkRunResponse:
        started_at = datetime.now(timezone.utc)
        wall_start = time.perf_counter()
        cpu_start = time.process_time()

        # Warm-up iterations (excluded from measurement statistics)
        for _ in range(payload.warmup_iterations):
            if (time.perf_counter() - wall_start) >= payload.max_duration_seconds:
                break
            self._execute_single_iteration(payload.benchmark_type, user_id, payload.use_live_llm)

        samples_ms: List[float] = []
        stage_totals = {
            "planning_ms": 0.0,
            "tool_execution_ms": 0.0,
            "evaluation_ms": 0.0,
            "reflection_ms": 0.0,
            "memory_retrieval_ms": 0.0,
        }
        counters = {"tool_executions": 0, "tool_failures": 0, "retries": 0, "timeouts": 0}
        llm_stats = {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "tokens_available": False}
        had_error = False

        for _ in range(payload.iterations):
            if (time.perf_counter() - wall_start) >= payload.max_duration_seconds:
                counters["timeouts"] += 1
                break
            iter_start = time.perf_counter()
            try:
                iter_res = self._execute_single_iteration(
                    payload.benchmark_type,
                    user_id,
                    payload.use_live_llm,
                )
                iter_ms = round((time.perf_counter() - iter_start) * 1000.0, 3)
                samples_ms.append(iter_ms)
                for k in stage_totals:
                    stage_totals[k] += float(iter_res["stages"].get(k, 0.0))
                for k in ("tool_executions", "tool_failures", "retries"):
                    counters[k] += int(iter_res["counters"].get(k, 0))
                llm_stats["llm_calls"] += int(iter_res["llm"].get("llm_calls", 0))
                if iter_res["llm"].get("tokens_available"):
                    llm_stats["tokens_available"] = True
                    llm_stats["prompt_tokens"] += int(iter_res["llm"].get("prompt_tokens") or 0)
                    llm_stats["completion_tokens"] += int(iter_res["llm"].get("completion_tokens") or 0)
            except Exception:
                had_error = True
                counters["tool_failures"] += 1

        total_wall_s = max(time.perf_counter() - wall_start, 1e-6)
        cpu_ms = round(max(time.process_time() - cpu_start, 0.0) * 1000.0, 3)
        total_duration_ms = round(total_wall_s * 1000.0, 3)
        cpu_pct = round(min((cpu_ms / total_duration_ms) * 100.0, 100.0), 2) if total_duration_ms > 0 else None

        rss_mb, peak_rss_mb = _read_process_memory_mb()
        active_tasks = (
            self._db.query(TaskModel)
            .filter(
                TaskModel.user_id == user_id,
                TaskModel.status.in_(["pending", "running", "awaiting_approval"]),
            )
            .count()
        )
        running_jobs = (
            self._db.query(BackgroundJobModel)
            .filter(BackgroundJobModel.status == "running")
            .count()
        )

        latency = self._compute_latency_stats(samples_ms)
        rounded_stages = {k: round(v, 3) for k, v in stage_totals.items()}
        non_zero_stages = {k: v for k, v in rounded_stages.items() if v > 0}
        slowest_stage = max(non_zero_stages, key=non_zero_stages.get) if non_zero_stages else None

        warnings: List[str] = []
        lat_thresh = payload.latency_warn_ms or DEFAULT_LATENCY_WARN_MS
        mem_thresh = payload.memory_warn_mb or DEFAULT_MEMORY_WARN_MB
        if latency.avg_ms is not None and latency.avg_ms > lat_thresh:
            warnings.append(f"Average latency ({latency.avg_ms} ms) exceeded threshold ({lat_thresh} ms).")
        if rss_mb is not None and rss_mb > mem_thresh:
            warnings.append(f"Process RSS ({rss_mb} MiB) exceeded threshold ({mem_thresh} MiB).")
        if counters["timeouts"] > 0:
            warnings.append(f"{counters['timeouts']} iteration(s) stopped due to max_duration_seconds ({payload.max_duration_seconds}s).")
        if counters["tool_failures"] > 0:
            warnings.append(f"{counters['tool_failures']} tool failure(s) occurred during benchmark.")
        if latency.small_sample:
            warnings.append(f"Small sample size (n={latency.sample_count} < 5); p95/median may be noisy.")

        status = "failed" if (len(samples_ms) == 0 and had_error) else (
            "partial" if (had_error or counters["timeouts"] > 0 or len(samples_ms) < payload.iterations) else "completed"
        )
        completed_at = datetime.now(timezone.utc)

        prompt_tok = llm_stats["prompt_tokens"] if llm_stats["tokens_available"] else None
        comp_tok = llm_stats["completion_tokens"] if llm_stats["tokens_available"] else None
        total_tok = (prompt_tok + comp_tok) if (prompt_tok is not None and comp_tok is not None) else None

        response = PerformanceBenchmarkRunResponse(
            run_id="pending",
            user_id=user_id,
            benchmark_type=payload.benchmark_type,
            status=status,
            warmup_iterations=payload.warmup_iterations,
            iterations=payload.iterations,
            total_duration_ms=total_duration_ms,
            latency=latency,
            stages=StageDurationsMs(
                planning_ms=rounded_stages["planning_ms"],
                tool_execution_ms=rounded_stages["tool_execution_ms"],
                evaluation_ms=rounded_stages["evaluation_ms"],
                reflection_ms=rounded_stages["reflection_ms"],
                memory_retrieval_ms=rounded_stages["memory_retrieval_ms"],
                slowest_stage=slowest_stage,
            ),
            resources=ResourceSnapshot(
                cpu_time_ms=cpu_ms,
                cpu_utilization_pct=cpu_pct,
                rss_mb=rss_mb,
                peak_rss_mb=peak_rss_mb,
                active_task_count=active_tasks,
                running_background_jobs=running_jobs,
                gpu_available=False,
                gpu_note="Unavailable (CPU-only runtime; GPU monitoring not enabled).",
            ),
            llm_usage=LLMUsageSummary(
                llm_calls=llm_stats["llm_calls"],
                prompt_tokens=prompt_tok,
                completion_tokens=comp_tok,
                total_tokens=total_tok,
                tokens_available=llm_stats["tokens_available"],
            ),
            counters=ExecutionCounters(**counters),
            warnings=warnings,
            agent_version=payload.agent_version,
            strategy_version=payload.strategy_version,
            use_live_llm=payload.use_live_llm,
            started_at=started_at,
            completed_at=completed_at,
        )

        audit_row = AuditLogModel(
            actor_user_id=user_id,
            event_type=PERF_EVENT_TYPE,
            resource_type="performance_benchmark",
            resource_id=payload.benchmark_type,
            action=status,
            outcome="success" if status == "completed" else "failure",
            metadata_json=response.model_dump(mode="json"),
        )
        self._db.add(audit_row)
        self._db.commit()
        self._db.refresh(audit_row)
        response.run_id = audit_row.id
        return response

    def _execute_single_iteration(
        self,
        benchmark_type: str,
        user_id: str,
        use_live_llm: bool,
    ) -> Dict[str, Any]:
        stages: Dict[str, float] = {}
        counters = {"tool_executions": 0, "tool_failures": 0, "retries": 0}
        llm_info = {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "tokens_available": False}

        if benchmark_type == "deterministic_tool":
            t0 = time.perf_counter()
            planner = TaskPlanner(llm=_DeterministicEvalLLM(), max_steps=self._settings.agent_max_plan_steps)
            plan = planner.create_plan("24 * 7 + 12", self._tools.list_tools(), [])
            stages["planning_ms"] = (time.perf_counter() - t0) * 1000.0

            t1 = time.perf_counter()
            res = self._tools.execute_tool("calculator", {"expression": "24 * 7 + 12"}, approved=False, user_id=user_id)
            stages["tool_execution_ms"] = (time.perf_counter() - t1) * 1000.0
            counters["tool_executions"] += 1
            if not res.success:
                counters["tool_failures"] += 1

            t2 = time.perf_counter()
            _ok = bool(res.success and plan)
            stages["evaluation_ms"] = (time.perf_counter() - t2) * 1000.0

            t3 = time.perf_counter()
            _summary = "ok" if _ok else "failed"
            stages["reflection_ms"] = (time.perf_counter() - t3) * 1000.0

        elif benchmark_type == "memory_retrieval":
            t0 = time.perf_counter()
            goal_tokens = _tokens("postgresql migration checklist and rollback plan")
            candidates = [
                ("ep1", "postgresql migration checklist with alembic upgrade head"),
                ("ep2", "frontend react vite dashboard styling"),
                ("ep3", "rollback plan for database schema migration"),
                ("ep4", "calculator arithmetic fast path"),
            ]
            scored = sorted(
                ((cid, _keyword_score(goal_tokens, text)) for cid, text in candidates),
                key=lambda x: x[1],
                reverse=True,
            )
            stages["memory_retrieval_ms"] = (time.perf_counter() - t0) * 1000.0
            t1 = time.perf_counter()
            _top = scored[0][0] if scored else None
            stages["evaluation_ms"] = (time.perf_counter() - t1) * 1000.0

        elif benchmark_type == "llm_planning":
            provider = self._llm if (use_live_llm and self._llm is not None) else _DeterministicEvalLLM()
            t0 = time.perf_counter()
            raw_resp = provider.generate(
                prompt="Plan a 2-step read-only analysis of workspace metrics.",
                system_prompt="Return a concise JSON plan.",
                json_mode=True,
            )
            stages["planning_ms"] = (time.perf_counter() - t0) * 1000.0
            llm_info["llm_calls"] += 1
            meta = raw_resp.raw_metadata or {}
            if "prompt_eval_count" in meta or "eval_count" in meta:
                llm_info["tokens_available"] = True
                llm_info["prompt_tokens"] = int(meta.get("prompt_eval_count") or 0)
                llm_info["completion_tokens"] = int(meta.get("eval_count") or 0)

        elif benchmark_type == "multi_step_workflow":
            t0 = time.perf_counter()
            wf = WorkflowDefinitionSchema(
                steps=[
                    {"step_id": 1, "name": "S1", "tool_name": "calculator", "params": {"expression": "10 + 20"}, "depends_on": []},
                    {"step_id": 2, "name": "S2", "tool_name": "calculator", "params": {"expression": "30 * 2"}, "depends_on": [1]},
                    {"step_id": 3, "name": "S3", "tool_name": "calculator", "params": {"expression": "60 - 5"}, "depends_on": [2]},
                ]
            )
            ordered = validate_workflow_definition(wf, self._tools)
            stages["planning_ms"] = (time.perf_counter() - t0) * 1000.0

            t1 = time.perf_counter()
            for step in ordered:
                res = self._tools.execute_tool(step.tool_name, step.params or {}, approved=False, user_id=user_id)
                counters["tool_executions"] += 1
                if not res.success:
                    counters["tool_failures"] += 1
            stages["tool_execution_ms"] = (time.perf_counter() - t1) * 1000.0

        elif benchmark_type == "document_data_processing":
            t0 = time.perf_counter()
            sample_csv = "region,revenue,cost\nnorth,1200,450\nsouth,980,410\neast,1540,620\nwest,1100,500\n"
            rows = list(csv.DictReader(io.StringIO(sample_csv)))
            summary = {
                "row_count": len(rows),
                "total_revenue": sum(int(r["revenue"]) for r in rows),
                "total_cost": sum(int(r["cost"]) for r in rows),
            }
            _serialized = json.dumps(summary)
            stages["tool_execution_ms"] = (time.perf_counter() - t0) * 1000.0
            counters["tool_executions"] += 1

        return {"stages": stages, "counters": counters, "llm": llm_info}

    @staticmethod
    def _compute_latency_stats(samples_ms: List[float]) -> LatencyStats:
        n = len(samples_ms)
        if n == 0:
            return LatencyStats(sample_count=0, small_sample=True)
        ordered = sorted(samples_ms)
        p95: Optional[float] = None
        if n >= 2:
            idx = min(int(round(0.95 * (n - 1))), n - 1)
            p95 = round(ordered[idx], 3)
        return LatencyStats(
            sample_count=n,
            small_sample=(n < 5),
            avg_ms=round(statistics.mean(ordered), 3),
            median_ms=round(statistics.median(ordered), 3),
            p95_ms=p95,
            min_ms=round(ordered[0], 3),
            max_ms=round(ordered[-1], 3),
        )

    def list_runs(
        self,
        user_id: str,
        benchmark_type: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> List[PerformanceBenchmarkRunResponse]:
        q = self._db.query(AuditLogModel).filter(
            AuditLogModel.actor_user_id == user_id,
            AuditLogModel.event_type == PERF_EVENT_TYPE,
        )
        if benchmark_type:
            q = q.filter(AuditLogModel.resource_id == benchmark_type)
        rows = q.order_by(desc(AuditLogModel.created_at)).offset(offset).limit(limit).all()
        return [self._row_to_response(r) for r in rows]

    def get_run(self, run_id: str, user_id: str) -> PerformanceBenchmarkRunResponse:
        row = (
            self._db.query(AuditLogModel)
            .filter(
                AuditLogModel.id == run_id,
                AuditLogModel.actor_user_id == user_id,
                AuditLogModel.event_type == PERF_EVENT_TYPE,
            )
            .first()
        )
        if row is None:
            raise PerformanceRunNotFoundError(f"Performance benchmark run '{run_id}' not found.")
        return self._row_to_response(row)

    def compare_runs(
        self,
        baseline_run_id: str,
        candidate_run_id: str,
        user_id: str,
    ) -> PerformanceComparisonResponse:
        base = self.get_run(baseline_run_id, user_id)
        cand = self.get_run(candidate_run_id, user_id)

        reasons: List[str] = []
        if base.benchmark_type != cand.benchmark_type:
            reasons.append(f"Benchmark types differ ('{base.benchmark_type}' vs '{cand.benchmark_type}').")
        if base.use_live_llm != cand.use_live_llm:
            reasons.append("LLM mode differs (live LLM vs deterministic stub).")
        if base.status not in ("completed", "partial") or cand.status not in ("completed", "partial"):
            reasons.append(f"Both runs must be completed/partial (got '{base.status}' and '{cand.status}').")
        if base.latency.avg_ms is None or cand.latency.avg_ms is None:
            reasons.append("One or both runs have no latency samples.")

        comparable = len(reasons) == 0
        avg_delta = (
            round(cand.latency.avg_ms - base.latency.avg_ms, 3)
            if base.latency.avg_ms is not None and cand.latency.avg_ms is not None
            else None
        )
        p95_delta = (
            round(cand.latency.p95_ms - base.latency.p95_ms, 3)
            if base.latency.p95_ms is not None and cand.latency.p95_ms is not None
            else None
        )
        rss_delta = (
            round(cand.resources.rss_mb - base.resources.rss_mb, 2)
            if base.resources.rss_mb is not None and cand.resources.rss_mb is not None
            else None
        )
        tok_delta = (
            cand.llm_usage.total_tokens - base.llm_usage.total_tokens
            if base.llm_usage.total_tokens is not None and cand.llm_usage.total_tokens is not None
            else None
        )

        if not comparable or avg_delta is None:
            verdict = "inconclusive"
        elif avg_delta < -0.5:
            verdict = "improved"
        elif avg_delta > 0.5:
            verdict = "regressed"
        else:
            verdict = "unchanged"

        comp_warnings: List[str] = []
        if base.latency.small_sample or cand.latency.small_sample:
            comp_warnings.append("One or both runs have small sample sizes (n < 5).")

        return PerformanceComparisonResponse(
            comparable=comparable,
            comparability_status="comparable" if comparable else "not_comparable",
            comparability_reasons=reasons,
            verdict=verdict,
            baseline=base,
            candidate=cand,
            avg_latency_delta_ms=avg_delta,
            p95_latency_delta_ms=p95_delta,
            rss_delta_mb=rss_delta,
            llm_calls_delta=cand.llm_usage.llm_calls - base.llm_usage.llm_calls,
            total_tokens_delta=tok_delta,
            slowest_stage_baseline=base.stages.slowest_stage,
            slowest_stage_candidate=cand.stages.slowest_stage,
            warnings=comp_warnings,
        )

    def get_trends(
        self,
        user_id: str,
        benchmark_type: Optional[str] = None,
        limit: int = 30,
    ) -> PerformanceTrendsResponse:
        q = self._db.query(AuditLogModel).filter(
            AuditLogModel.actor_user_id == user_id,
            AuditLogModel.event_type == PERF_EVENT_TYPE,
        )
        if benchmark_type:
            q = q.filter(AuditLogModel.resource_id == benchmark_type)
        rows = list(reversed(q.order_by(desc(AuditLogModel.created_at)).limit(limit).all()))
        runs = [self._row_to_response(r) for r in rows]

        timeline = [
            PerformanceTrendPoint(
                run_id=r.run_id,
                benchmark_type=r.benchmark_type,
                avg_ms=r.latency.avg_ms,
                p95_ms=r.latency.p95_ms,
                rss_mb=r.resources.rss_mb,
                llm_calls=r.llm_usage.llm_calls,
                slowest_stage=r.stages.slowest_stage,
                warnings_count=len(r.warnings),
                agent_version=r.agent_version,
                strategy_version=r.strategy_version,
                started_at=r.started_at,
            )
            for r in runs
        ]

        by_type: Dict[str, List[float]] = {}
        for r in runs:
            if r.latency.avg_ms is not None:
                by_type.setdefault(r.benchmark_type, []).append(r.latency.avg_ms)

        by_type_avg = {
            t: round(sum(vals) / len(vals), 3) if vals else None
            for t, vals in by_type.items()
        }

        return PerformanceTrendsResponse(
            total_runs=len(runs),
            timeline=timeline,
            by_type_avg_ms=by_type_avg,
            warning_count_total=sum(len(r.warnings) for r in runs),
        )

    @staticmethod
    def _row_to_response(row: AuditLogModel) -> PerformanceBenchmarkRunResponse:
        payload = dict(row.metadata_json or {})
        payload["run_id"] = row.id
        return PerformanceBenchmarkRunResponse(**payload)
