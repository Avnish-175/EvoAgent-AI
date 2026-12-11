"""Workflow Learner: proposes pending declarative workflows from repeated validated tool sequences."""

from collections import defaultdict
from typing import Dict, List, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import EpisodicMemoryModel, LearningProposalModel, TaskModel

logger = get_logger(__name__)


class WorkflowLearner:
    """Identifies recurring multi-step tool workflows and creates pending approval proposals."""

    def __init__(self, db: Session, min_evidence: int = 2) -> None:
        self._db = db
        self._min_evidence = min_evidence

    def discover_and_propose_workflows(
        self,
        user_id: Optional[str] = None,
        source_task_id: Optional[str] = None,
    ) -> List[LearningProposalModel]:
        q = self._db.query(EpisodicMemoryModel).filter(
            EpisodicMemoryModel.outcome == "completed"
        )
        if user_id is not None:
            q = q.filter(EpisodicMemoryModel.user_id == user_id)

        episodes = q.order_by(desc(EpisodicMemoryModel.updated_at)).limit(30).all()
        if len(episodes) < self._min_evidence:
            return []

        buckets: Dict[str, List[tuple]] = defaultdict(list)
        for ep in episodes:
            if not (ep.evaluation_json or {}).get("task_succeeded", False):
                continue
            task = self._db.query(TaskModel).filter(TaskModel.id == ep.task_id).first()
            if not task or not task.plan_json:
                continue
            tool_steps = [
                s for s in task.plan_json
                if isinstance(s, dict) and s.get("action_type") == "tool" and s.get("tool_name")
            ]
            if len(tool_steps) < 2:
                continue
            sig = "->".join(str(s["tool_name"]) for s in tool_steps)
            buckets[sig].append((ep, tool_steps))

        existing_keys = {
            p.artifact_key
            for p in self._db.query(LearningProposalModel)
            .filter(
                LearningProposalModel.artifact_type == "workflow",
                LearningProposalModel.status.in_(["pending", "approved", "activated"]),
            )
            .all()
        }

        created: List[LearningProposalModel] = []
        for sig, items in buckets.items():
            if len(items) < self._min_evidence:
                continue
            wf_key = f"wf_{sig.replace('->', '_')}"[:128]
            if wf_key in existing_keys:
                continue

            sample_ep, sample_steps = items[0]
            steps_def = [
                {
                    "step_id": idx,
                    "name": str(s.get("description") or f"Step {idx}")[:120],
                    "tool_name": s["tool_name"],
                    "operation": (s.get("tool_params") or {}).get("operation"),
                    "params": s.get("tool_params") or {},
                    "depends_on": [idx - 1] if idx > 1 else [],
                    "required": True,
                }
                for idx, s in enumerate(sample_steps, start=1)
            ]

            proposal = LearningProposalModel(
                user_id=sample_ep.user_id,
                artifact_type="workflow",
                artifact_key=wf_key,
                title=f"Learned Workflow: {sig}",
                description=(
                    f"Recurring multi-step tool sequence ({sig}) observed across "
                    f"{len(items)} validated episodes."
                ),
                proposed_version=1,
                status="pending",  # Never automatically active
                confidence_score=round(min(0.9, 0.5 + 0.1 * len(items)), 3),
                evidence_count=len(items),
                supporting_episode_ids=[ep.id for ep, _ in items[:10]],
                evidence_summary_json={"tool_sequence": sig, "evidence_count": len(items)},
                payload_json={
                    "name": wf_key,
                    "description": f"Learned workflow for {sig}",
                    "steps": steps_def,
                },
                source_task_id=source_task_id,
            )
            self._db.add(proposal)
            created.append(proposal)
            existing_keys.add(wf_key)

        if created:
            self._db.commit()
            for p in created:
                self._db.refresh(p)
        return created
