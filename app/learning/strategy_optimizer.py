"""Strategy Optimizer: evaluates planning strategies and recommends pending improvements."""

from abc import ABC, abstractmethod
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import (
    AuditLogModel,
    LearningProposalModel,
    LearningVersionModel,
    StrategySnapshotModel,
    TaskModel,
)
from app.learning.base import LearningArtifactVersion
from app.schemas.learning import StrategyMetricsItem

logger = get_logger(__name__)

_MIN_STRATEGY_EVIDENCE = 3


class StrategyOptimizerInterface(ABC):
    """Optimizes high-level planning strategies in a versioned, reversible manner."""

    @abstractmethod
    def select_strategy_for_context(
        self,
        task_category: str,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Select an active approved strategy for a task category using historical evidence."""
        preferred_key = (
            "tool_assisted_planning"
            if task_category in ("workspace_analysis", "research", "arithmetic")
            else ("multi_step_decomposition" if task_category == "workflow" else "direct_reasoning_planning")
        )
        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.artifact_type == "strategy",
            LearningVersionModel.is_active.is_(True),
        )
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        else:
            q = q.filter(LearningVersionModel.is_global.is_(True))

        active_rows = q.order_by(desc(LearningVersionModel.version)).all()
        matched = next((r for r in active_rows if r.artifact_key == preferred_key), None)
        if matched is not None:
            payload = matched.payload_json or {}
            return {
                "strategy_key": matched.artifact_key,
                "version": matched.version,
                "guidance": payload.get("planning_guidance"),
                "provenance": "active_strategy_version",
            }
        return {
            "strategy_key": preferred_key,
            "version": None,
            "guidance": None,
            "provenance": "default_heuristic",
        }

    def optimize_strategy(
        self, strategy_key: str, recent_task_ids: List[str]
    ) -> LearningArtifactVersion:
        """Compute a new versioned strategy configuration."""

    @abstractmethod
    def rollback_strategy(self, version_id: str, reason: str) -> bool:
        """Revert a strategy version to its parent version."""


class PostgresStrategyOptimizer(StrategyOptimizerInterface):
    """Tracks planning strategy outcomes and proposes non-automatic strategy adjustments."""

    def __init__(self, db: Session, min_evidence: int = _MIN_STRATEGY_EVIDENCE) -> None:
        self._db = db
        self._min_evidence = min_evidence

    @staticmethod
    def _classify_task_strategy(task: TaskModel) -> str:
        plan = task.plan_json or []
        uses_tool = any(
            isinstance(s, dict) and s.get("action_type") == "tool" for s in plan
        )
        if uses_tool:
            return "tool_assisted_planning"
        if len(plan) >= 3:
            return "multi_step_decomposition"
        return "direct_reasoning_planning"

    def compute_strategy_metrics(self, limit: int = 40) -> List[StrategyMetricsItem]:
        """Aggregate observed performance metrics per planning strategy."""
        tasks = (
            self._db.query(TaskModel)
            .filter(TaskModel.status.in_(["completed", "failed"]))
            .order_by(desc(TaskModel.created_at))
            .limit(limit)
            .all()
        )
        buckets: Dict[str, List[TaskModel]] = defaultdict(list)
        for t in tasks:
            buckets[self._classify_task_strategy(t)].append(t)

        active_versions = (
            self._db.query(LearningVersionModel)
            .filter(
                LearningVersionModel.artifact_type == "strategy",
                LearningVersionModel.is_active.is_(True),
            )
            .all()
        )
        version_map = {v.artifact_key: v.version for v in active_versions}

        metrics: List[StrategyMetricsItem] = []
        for key, group in buckets.items():
            total = len(group)
            succ = sum(
                1
                for t in group
                if t.status == "completed"
                and bool((t.evaluation_json or {}).get("task_succeeded", False))
            )
            fail = total - succ
            rate = round(succ / total, 4) if total else 0.0
            confs = [
                float((t.evaluation_json or {}).get("confidence", 0.5)) for t in group
            ]
            avg_conf = round(sum(confs) / len(confs), 4) if confs else 0.0

            rec = None
            if total >= self._min_evidence and rate < 0.6:
                rec = (
                    f"Strategy '{key}' has {int(rate * 100)}% success across {total} tasks; "
                    "consider adding verification or decomposition steps."
                )
            elif total >= self._min_evidence and rate >= 0.8:
                rec = f"Strategy '{key}' is performing well ({int(rate * 100)}% success)."

            metrics.append(
                StrategyMetricsItem(
                    strategy_key=key,
                    total_uses=total,
                    successful_uses=succ,
                    failed_uses=fail,
                    success_rate=rate,
                    avg_confidence=avg_conf,
                    active_version=version_map.get(key),
                    recommendation=rec,
                )
            )
        return metrics

    def propose_strategy_recommendations(
        self,
        source_task_id: Optional[str] = None,
        source_feedback_id: Optional[str] = None,
    ) -> List[LearningProposalModel]:
        """Generate pending strategy improvement proposals when evidence is sufficient."""
        metrics = self.compute_strategy_metrics(limit=40)
        existing_pending = {
            p.artifact_key
            for p in self._db.query(LearningProposalModel)
            .filter(
                LearningProposalModel.artifact_type == "strategy",
                LearningProposalModel.status == "pending",
            )
            .all()
        }

        created: List[LearningProposalModel] = []
        recent_regressions = (
            self._db.query(AuditLogModel)
            .filter(AuditLogModel.event_type == "regression_report")
            .order_by(desc(AuditLogModel.created_at))
            .limit(10)
            .all()
        )
        regression_count = sum(
            1 for r in recent_regressions if (r.metadata_json or {}).get("verdict") == "regression"
        )
        recent_perf = (
            self._db.query(AuditLogModel)
            .filter(AuditLogModel.event_type == "performance_benchmark_run")
            .order_by(desc(AuditLogModel.created_at))
            .limit(10)
            .all()
        )
        perf_warnings = sum(
            len((r.metadata_json or {}).get("warnings") or []) for r in recent_perf
        )

        for item in metrics:
            if item.total_uses < self._min_evidence:
                continue
            if item.success_rate >= 0.65 and regression_count == 0:
                continue
            if item.success_rate >= 0.85:
                continue
            if item.strategy_key in existing_pending:
                continue

            proposal = LearningProposalModel(
                artifact_type="strategy",
                artifact_key=item.strategy_key,
                title=f"Strategy Tuning: {item.strategy_key.replace('_', ' ').title()}",
                description=(
                    f"Observed {item.failed_uses} failures out of {item.total_uses} tasks "
                    f"({int(item.success_rate * 100)}% success rate; {regression_count} recent regression(s), "
                    f"{perf_warnings} performance warning(s)). "
                    "Recommend adding an explicit verification step in planning (correlation only; requires review)."
                ),
                proposed_version=(item.active_version or 0) + 1,
                status="pending",
                confidence_score=round(min(0.9, 0.4 + 0.1 * item.total_uses), 3),
                evidence_count=item.total_uses,
                supporting_episode_ids=[],
                evidence_summary_json={
                    "total_uses": item.total_uses,
                    "successful_uses": item.successful_uses,
                    "failed_uses": item.failed_uses,
                    "success_rate": item.success_rate,
                    "recent_regressions": regression_count,
                    "recent_performance_warnings": perf_warnings,
                    "correlation_only_requires_human_approval": True,
                },
                payload_json={
                    "strategy_key": item.strategy_key,
                    "planning_guidance": (
                        f"For {item.strategy_key}, include an explicit verification reasoning step "
                        "before finalizing the response."
                    ),
                },
                source_task_id=source_task_id,
                source_feedback_id=source_feedback_id,
            )
            self._db.add(proposal)
            created.append(proposal)
            existing_pending.add(item.strategy_key)

        if created:
            self._db.commit()
            for p in created:
                self._db.refresh(p)
        return created

    def select_strategy_for_context(
        self,
        task_category: str,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Select an active approved strategy for a task category using historical evidence."""
        preferred_key = (
            "tool_assisted_planning"
            if task_category in ("workspace_analysis", "research", "arithmetic")
            else ("multi_step_decomposition" if task_category == "workflow" else "direct_reasoning_planning")
        )
        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.artifact_type == "strategy",
            LearningVersionModel.is_active.is_(True),
        )
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        else:
            q = q.filter(LearningVersionModel.is_global.is_(True))

        active_rows = q.order_by(desc(LearningVersionModel.version)).all()
        matched = next((r for r in active_rows if r.artifact_key == preferred_key), None)
        if matched is not None:
            payload = matched.payload_json or {}
            return {
                "strategy_key": matched.artifact_key,
                "version": matched.version,
                "guidance": payload.get("planning_guidance"),
                "provenance": "active_strategy_version",
            }
        return {
            "strategy_key": preferred_key,
            "version": None,
            "guidance": None,
            "provenance": "default_heuristic",
        }

    def optimize_strategy(
        self, strategy_key: str, recent_task_ids: List[str]
    ) -> LearningArtifactVersion:
        """Create a pending strategy recommendation artifact without activating it."""
        proposals = self.propose_strategy_recommendations(
            source_task_id=recent_task_ids[0] if recent_task_ids else None
        )
        if proposals:
            p = proposals[0]
            return LearningArtifactVersion(
                id=p.id,
                artifact_type="strategy",
                artifact_key=p.artifact_key,
                version=p.proposed_version,
                payload=p.payload_json,
                confidence_score=p.confidence_score,
                is_active=False,
            )
        return LearningArtifactVersion(
            artifact_type="strategy",
            artifact_key=strategy_key,
            version=1,
            payload={"status": "insufficient_evidence"},
            confidence_score=0.0,
            is_active=False,
        )

    def rollback_strategy(self, version_id: str, reason: str) -> bool:
        target = (
            self._db.query(LearningVersionModel)
            .filter(
                LearningVersionModel.id == version_id,
                LearningVersionModel.artifact_type == "strategy",
            )
            .first()
        )
        if not target:
            return False
        try:
            siblings = (
                self._db.query(LearningVersionModel)
                .filter(
                    LearningVersionModel.artifact_type == "strategy",
                    LearningVersionModel.artifact_key == target.artifact_key,
                )
                .all()
            )
            for row in siblings:
                if row.is_active:
                    row.is_active = False
                    row.status = "rolled_back"
                    row.rollback_reason = reason
            if target.parent_version_id:
                parent = next(
                    (r for r in siblings if r.id == target.parent_version_id), None
                )
                if parent:
                    parent.is_active = True
                    parent.status = "active"
            self._db.commit()
            return True
        except Exception as exc:
            self._db.rollback()
            logger.error("Strategy rollback failed for %s: %s", version_id, exc)
            return False

    def analyze_strategy_trends(
        self, window_days: int = 7, limit: int = 40
    ) -> List[StrategySnapshotModel]:
        """Compute strategy metrics over a lookback window, detect trends/degradation, and persist snapshots."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
        tasks = (
            self._db.query(TaskModel)
            .filter(
                TaskModel.status.in_(["completed", "failed"]),
                TaskModel.created_at >= cutoff,
            )
            .order_by(desc(TaskModel.created_at))
            .limit(limit)
            .all()
        )
        buckets: Dict[str, List[TaskModel]] = defaultdict(list)
        for t in tasks:
            buckets[self._classify_task_strategy(t)].append(t)

        active_versions = (
            self._db.query(LearningVersionModel)
            .filter(
                LearningVersionModel.artifact_type == "strategy",
                LearningVersionModel.is_active.is_(True),
            )
            .all()
        )
        version_map = {v.artifact_key: v.version for v in active_versions}

        snapshots: List[StrategySnapshotModel] = []
        for key, group in buckets.items():
            total = len(group)
            succ = sum(
                1
                for t in group
                if t.status == "completed"
                and bool((t.evaluation_json or {}).get("task_succeeded", False))
            )
            fail = total - succ
            rate = round(succ / total, 4) if total else 0.0
            confs = [float((t.evaluation_json or {}).get("confidence", 0.5)) for t in group]
            avg_conf = round(sum(confs) / len(confs), 4) if confs else 0.0

            prev = (
                self._db.query(StrategySnapshotModel)
                .filter(StrategySnapshotModel.strategy_key == key)
                .order_by(desc(StrategySnapshotModel.snapshot_at))
                .first()
            )

            degradation = False
            if total < self._min_evidence:
                trend = "insufficient_data"
            elif prev and prev.total_uses >= self._min_evidence:
                delta = rate - prev.success_rate
                if delta <= -0.15 or rate < 0.55:
                    trend = "degrading"
                    degradation = True
                elif delta >= 0.1:
                    trend = "improving"
                else:
                    trend = "stable"
            else:
                if rate < 0.55:
                    trend = "degrading"
                    degradation = True
                else:
                    trend = "stable"

            snap = StrategySnapshotModel(
                strategy_key=key,
                active_version=version_map.get(key),
                total_uses=total,
                successful_uses=succ,
                failed_uses=fail,
                success_rate=rate,
                avg_confidence=avg_conf,
                trend_direction=trend,
                degradation_detected=degradation,
                window_days=window_days,
            )
            self._db.add(snap)
            snapshots.append(snap)

        if snapshots:
            self._db.commit()
            for s in snapshots:
                self._db.refresh(s)
        return snapshots

    def get_strategy_trends(self, limit: int = 30) -> List[StrategySnapshotModel]:
        """Return historical strategy performance snapshots."""
        return (
            self._db.query(StrategySnapshotModel)
            .order_by(desc(StrategySnapshotModel.snapshot_at))
            .limit(limit)
            .all()
        )

    def select_strategy_for_goal(self, goal: str, limit: int = 40) -> Dict[str, Any]:
        """Select a recommended planning strategy based on task category and historical evidence."""
        goal_lower = goal.lower()
        if any(kw in goal_lower for kw in ("calculate", "compute", "sum", "multiply", "+", "*", "/")):
            category = "tool_assisted_planning"
        elif len(goal.split()) >= 12:
            category = "multi_step_decomposition"
        else:
            category = "direct_reasoning_planning"

        metrics = {m.strategy_key: m for m in self.compute_strategy_metrics(limit=limit)}
        chosen = metrics.get(category)
        if not chosen or chosen.total_uses < self._min_evidence:
            return {
                "strategy_key": category,
                "evidence_sufficient": False,
                "note": "Insufficient historical evidence; using default bounded planning.",
            }
        return {
            "strategy_key": category,
            "evidence_sufficient": True,
            "observed_success_rate": chosen.success_rate,
            "total_uses": chosen.total_uses,
            "note": "Based on observed correlation over bounded history (not causal proof).",
        }
