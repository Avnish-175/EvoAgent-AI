"""MetricsService: bounded, user-isolated observability metrics for EvoAgent AI."""

from typing import Any, Dict, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.db.models import (
    BackgroundJobModel,
    ExecutionLogModel,
    LearningProposalModel,
    TaskModel,
    ToolApprovalModel,
)


class MetricsService:
    """Computes aggregate agent, memory, tool, learning, and scheduler metrics using bounded queries."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def get_metrics(
        self,
        user_id: str,
        include_global_scheduler: bool = False,
        sample_limit: int = 100,
    ) -> Dict[str, Any]:
        tasks = (
            self._db.query(TaskModel)
            .filter(TaskModel.user_id == user_id)
            .order_by(desc(TaskModel.created_at))
            .limit(sample_limit)
            .all()
        )
        total_tasks = len(tasks)
        completed = [t for t in tasks if t.status == "completed"]
        success_rate = round(len(completed) / total_tasks, 4) if total_tasks else 0.0

        durations = []
        llm_calls_list = []
        planning_attempts_list = []
        eval_attempts_list = []
        memory_retrievals = 0
        reused_proc_tasks = 0

        for t in tasks:
            if t.created_at and t.completed_at:
                durations.append((t.completed_at - t.created_at).total_seconds())
            rm = (t.evaluation_json or {}).get("runtime_metrics") or {}
            if rm:
                llm_calls_list.append(int(rm.get("llm_calls", 0)))
                planning_attempts_list.append(int(rm.get("planning_attempts", 0)))
                eval_attempts_list.append(int(rm.get("evaluation_attempts", 0)))
                memory_retrievals += int(rm.get("memory_retrieval_count", 0))
                if int(rm.get("reused_procedures_count", 0)) > 0:
                    reused_proc_tasks += 1

        avg_duration = round(sum(durations) / len(durations), 3) if durations else 0.0
        avg_llm_calls = (
            round(sum(llm_calls_list) / len(llm_calls_list), 2)
            if llm_calls_list
            else 0.0
        )
        avg_planning = (
            round(sum(planning_attempts_list) / len(planning_attempts_list), 2)
            if planning_attempts_list
            else 0.0
        )
        avg_eval = (
            round(sum(eval_attempts_list) / len(eval_attempts_list), 2)
            if eval_attempts_list
            else 0.0
        )
        proc_reuse_rate = (
            round(reused_proc_tasks / total_tasks, 4) if total_tasks else 0.0
        )

        # Tool execution success/failure rate (scoped to user)
        tool_logs = (
            self._db.query(ExecutionLogModel)
            .filter(
                ExecutionLogModel.user_id == user_id,
                ExecutionLogModel.phase == "tool_call",
            )
            .order_by(desc(ExecutionLogModel.created_at))
            .limit(sample_limit)
            .all()
        )
        tool_total = len(tool_logs)
        tool_success = sum(1 for l in tool_logs if l.status == "success")
        tool_success_rate = round(tool_success / tool_total, 4) if tool_total else 0.0

        # Learning proposal acceptance rate (scoped to user)
        proposals = (
            self._db.query(LearningProposalModel)
            .filter(LearningProposalModel.user_id == user_id)
            .order_by(desc(LearningProposalModel.created_at))
            .limit(sample_limit)
            .all()
        )
        decided = [
            p for p in proposals if p.status in ("approved", "activated", "rejected")
        ]
        accepted = [p for p in decided if p.status in ("approved", "activated")]
        proposal_acceptance_rate = (
            round(len(accepted) / len(decided), 4) if decided else 0.0
        )

        # Approval wait time (scoped to user)
        approvals = (
            self._db.query(ToolApprovalModel)
            .filter(
                ToolApprovalModel.user_id == user_id,
                ToolApprovalModel.reviewed_at.isnot(None),
            )
            .order_by(desc(ToolApprovalModel.requested_at))
            .limit(sample_limit)
            .all()
        )
        wait_times = [
            (a.reviewed_at - a.requested_at).total_seconds()
            for a in approvals
            if a.reviewed_at and a.requested_at
        ]
        avg_approval_wait = (
            round(sum(wait_times) / len(wait_times), 3) if wait_times else 0.0
        )

        # Scheduler duration (only exposed when operator/admin or user-owned)
        sched_q = self._db.query(BackgroundJobModel).filter(
            BackgroundJobModel.duration_seconds.isnot(None)
        )
        if not include_global_scheduler:
            sched_q = sched_q.filter(BackgroundJobModel.user_id == user_id)
        jobs = sched_q.order_by(desc(BackgroundJobModel.created_at)).limit(25).all()
        job_durations = [float(j.duration_seconds) for j in jobs if j.duration_seconds is not None]
        avg_sched_duration = (
            round(sum(job_durations) / len(job_durations), 3) if job_durations else 0.0
        )

        return {
            "sample_size": total_tasks,
            "task_success_rate": success_rate,
            "avg_task_duration_seconds": avg_duration,
            "avg_llm_calls_per_task": avg_llm_calls,
            "avg_planning_attempts": avg_planning,
            "avg_evaluation_attempts": avg_eval,
            "memory_retrieval_count": memory_retrievals,
            "procedure_reuse_rate": proc_reuse_rate,
            "tool_calls_total": tool_total,
            "tool_success_rate": tool_success_rate,
            "learning_proposal_acceptance_rate": proposal_acceptance_rate,
            "avg_approval_wait_seconds": avg_approval_wait,
            "avg_scheduler_duration_seconds": avg_sched_duration,
        }
