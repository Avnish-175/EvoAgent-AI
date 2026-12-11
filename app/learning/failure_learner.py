"""Phase 10 Failure Learning & Recovery Intelligence."""

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import AuditLogModel

logger = get_logger(__name__)

FAILURE_EVENT_TYPE = "failure_pattern"

FAILURE_CATEGORIES: Tuple[str, ...] = (
    "invalid_plan",
    "unavailable_tool",
    "execution_error",
    "timeout",
    "approval_rejection",
    "memory_retrieval_problem",
    "incomplete_result",
)

_TRANSIENT_CATEGORIES: Set[str] = {"timeout", "memory_retrieval_problem"}


def _tokens(text: str) -> Set[str]:
    stop = {"the", "and", "for", "with", "that", "this", "from", "into", "what", "how"}
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 3 and w not in stop}


def classify_failure(
    error_message: Optional[str],
    execution_logs: Optional[List[Dict[str, Any]]] = None,
    evaluation: Optional[Dict[str, Any]] = None,
) -> Tuple[str, bool, str, str]:
    """Classify failure into a structured category, transience, safe recovery action, and guidance."""
    err = (error_message or "").lower()
    eval_data = evaluation or {}
    issues_text = " ".join(str(i) for i in (eval_data.get("issues") or [])).lower()
    combined = f"{err} {issues_text}"

    if "timeout" in combined or "timed out" in combined:
        return (
            "timeout",
            True,
            "decompose_smaller",
            "Break the task into smaller bounded steps or reduce input size; retry only read-only steps.",
        )
    if "rejected" in combined or "approval" in combined or "denied" in combined:
        return (
            "approval_rejection",
            False,
            "request_approval",
            "Action was blocked or rejected by HITL/safety policy; do not auto-retry without explicit approval.",
        )
    if "unregistered" in combined or "not in allowlist" in combined or "unknown tool" in combined or "not found" in combined:
        return (
            "unavailable_tool",
            False,
            "use_alternative_tool",
            "Requested tool is unavailable or not allowlisted; select an allowlisted tool or reasoning step.",
        )
    if "plan" in combined or "malformed json" in combined or "cycle" in combined:
        return (
            "invalid_plan",
            False,
            "clarify",
            "Planning failed or produced an invalid structure; simplify goal or request clarification.",
        )
    if "memory" in combined or "retrieval" in combined or "chromadb" in combined:
        return (
            "memory_retrieval_problem",
            True,
            "proceed_without_memory",
            "Memory retrieval encountered an issue; fall back to direct bounded planning.",
        )
    if eval_data.get("recommended_action") in ("clarify", "stop") or "incomplete" in combined:
        return (
            "incomplete_result",
            False,
            "clarify",
            "Execution produced incomplete results; gather missing context or clarify requirements.",
        )
    return (
        "execution_error",
        False,
        "avoid_failed_approach",
        "Tool or execution error occurred; avoid repeating identical parameters without adjustment.",
    )


class FailureLearner:
    """Tracks categorized failures, detects recurring patterns, and recommends safe recovery actions."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def analyze_and_record_failure(
        self,
        user_id: Optional[str],
        task_id: str,
        goal: str,
        error_message: Optional[str] = None,
        execution_logs: Optional[List[Dict[str, Any]]] = None,
        evaluation: Optional[Dict[str, Any]] = None,
        reused_procedure_keys: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Categorize and record a failed task without treating it as successful learning."""
        category, is_transient, recovery_action, recommendation = classify_failure(
            error_message=error_message,
            execution_logs=execution_logs,
            evaluation=evaluation,
        )

        goal_tokens = _tokens(goal)
        prior_rows = (
            self._db.query(AuditLogModel)
            .filter(
                AuditLogModel.actor_user_id == user_id,
                AuditLogModel.event_type == FAILURE_EVENT_TYPE,
                AuditLogModel.action == category,
            )
            .order_by(desc(AuditLogModel.created_at))
            .limit(20)
            .all()
        )

        similar_count = 0
        for row in prior_rows:
            meta = row.metadata_json or {}
            prior_tokens = _tokens(str(meta.get("goal", "")))
            if goal_tokens and prior_tokens and (len(goal_tokens & prior_tokens) / max(len(goal_tokens), 1)) >= 0.4:
                similar_count += 1

        occurrence_count = similar_count + 1
        persistence = "transient" if (is_transient and occurrence_count < 2) else "persistent"

        metadata = {
            "task_id": task_id,
            "goal": goal[:300],
            "failure_category": category,
            "persistence": persistence,
            "occurrence_count": occurrence_count,
            "recovery_action": recovery_action,
            "recommendation": recommendation,
            "error_summary": (error_message or "")[:300],
            "reused_procedure_keys": list(reused_procedure_keys or []),
        }

        audit_row = AuditLogModel(
            actor_user_id=user_id,
            event_type=FAILURE_EVENT_TYPE,
            resource_type="task",
            resource_id=task_id,
            action=category,
            outcome="failure",
            metadata_json=metadata,
        )
        self._db.add(audit_row)
        self._db.commit()
        logger.info(
            "Recorded failure pattern task_id=%s category=%s persistence=%s count=%s",
            task_id,
            category,
            persistence,
            occurrence_count,
        )
        return metadata

    def retrieve_relevant_failures(
        self,
        goal: str,
        user_id: Optional[str],
        limit: int = 3,
    ) -> List[Dict[str, Any]]:
        """Retrieve user-scoped prior failure patterns relevant to the incoming goal."""
        if not user_id:
            return []
        goal_tokens = _tokens(goal)
        if not goal_tokens:
            return []

        rows = (
            self._db.query(AuditLogModel)
            .filter(
                AuditLogModel.actor_user_id == user_id,
                AuditLogModel.event_type == FAILURE_EVENT_TYPE,
            )
            .order_by(desc(AuditLogModel.created_at))
            .limit(30)
            .all()
        )

        scored: List[Tuple[float, Dict[str, Any]]] = []
        for row in rows:
            meta = dict(row.metadata_json or {})
            prior_tokens = _tokens(str(meta.get("goal", "")))
            if not prior_tokens:
                continue
            sim = len(goal_tokens & prior_tokens) / max(len(goal_tokens | prior_tokens), 1)
            if sim >= 0.25:
                meta["similarity"] = round(sim, 4)
                meta["created_at"] = row.created_at.isoformat() if row.created_at else None
                scored.append((sim, meta))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:limit]]

    def list_failure_patterns(
        self,
        user_id: Optional[str],
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        """List bounded user-scoped failure patterns for observability."""
        if not user_id:
            return []
        rows = (
            self._db.query(AuditLogModel)
            .filter(
                AuditLogModel.actor_user_id == user_id,
                AuditLogModel.event_type == FAILURE_EVENT_TYPE,
            )
            .order_by(desc(AuditLogModel.created_at))
            .limit(limit)
            .all()
        )
        results: List[Dict[str, Any]] = []
        for row in rows:
            meta = dict(row.metadata_json or {})
            meta["id"] = row.id
            meta["created_at"] = row.created_at.isoformat() if row.created_at else None
            results.append(meta)
        return results
