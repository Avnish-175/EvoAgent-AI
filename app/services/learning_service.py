"""LearningService: orchestrates idempotent learning cycles, proposal reviews, and version rollbacks."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import (
    FeedbackModel,
    LearningProposalModel,
    LearningRunModel,
    LearningVersionModel,
    WorkflowModel,
    WorkflowVersionModel,
)
from app.learning.experience_evaluator import PostgresExperienceEvaluator
from app.learning.feedback_processor import PostgresFeedbackProcessor
from app.learning.skill_learner import PostgresSkillLearner
from app.learning.strategy_optimizer import PostgresStrategyOptimizer
from app.learning.workflow_learner import WorkflowLearner
from app.schemas.learning import StrategyMetricsItem
from app.services.audit_service import AuditService

logger = get_logger(__name__)

SUPPORTED_ARTIFACT_TYPES = {"procedure", "skill", "strategy", "procedural_rule", "workflow"}


class LearningNotFoundError(Exception):
    """Raised when a proposal or version is not found."""


class LearningStateError(Exception):
    """Raised on invalid proposal/version state transitions."""


class LearningService:
    """Coordinates evidence-based, human-approved, reversible learning workflows."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._feedback_processor = PostgresFeedbackProcessor(db)
        self._experience_evaluator = PostgresExperienceEvaluator(db)
        self._skill_learner = PostgresSkillLearner(db)
        self._strategy_optimizer = PostgresStrategyOptimizer(db)
        self._workflow_learner = WorkflowLearner(db)
        self._audit = AuditService(db)

    def run_learning_cycle(
        self,
        task_id: str,
        feedback_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute an idempotent learning cycle after task completion or feedback."""
        idempotency_key = f"{task_id}:{feedback_id or 'task'}"
        existing_run = (
            self._db.query(LearningRunModel)
            .filter(LearningRunModel.idempotency_key == idempotency_key)
            .first()
        )
        if existing_run:
            logger.info(
                "Skipping duplicate learning cycle: idempotency_key=%s run_id=%s",
                idempotency_key,
                existing_run.id,
            )
            return {"skipped": True, "reason": "Already processed", "run_id": existing_run.id}

        try:
            feedback_signal = None
            if feedback_id:
                fb = (
                    self._db.query(FeedbackModel)
                    .filter(FeedbackModel.id == feedback_id)
                    .first()
                )
                if fb:
                    feedback_signal = self._feedback_processor.process_feedback(
                        task_id=fb.task_id,
                        rating=fb.rating,
                        is_helpful=fb.is_helpful,
                        comment=fb.comment,
                        correction=fb.correction,
                    )

            exp_score = self._experience_evaluator.evaluate_experience(task_id)

            # Negative feedback reduces confidence on reused procedures without deleting history
            if feedback_signal is not None and (
                feedback_signal.rating <= 2 or not feedback_signal.is_helpful
            ):
                from app.db.models import TaskModel
                from app.memory.procedural import PostgresProceduralMemory

                task_row = self._db.query(TaskModel).filter(TaskModel.id == task_id).first()
                reused_info = ((task_row.evaluation_json or {}).get("adaptive_intelligence") or {}).get("planning_rationale", {}).get("reused_procedures", []) if task_row else []
                proc_mem = PostgresProceduralMemory(self._db)
                for proc in reused_info:
                    pkey = proc.get("procedure_key")
                    if pkey:
                        proc_mem.record_procedure_outcome(
                            procedure_key=pkey,
                            succeeded=False,
                            user_id=user_id,
                        )

            skill_proposals: List[LearningProposalModel] = []
            workflow_proposals: List[LearningProposalModel] = []
            if exp_score.is_validated_for_learning:
                skill_proposals = self._skill_learner.discover_and_propose_skills(
                    source_task_id=task_id,
                    source_feedback_id=feedback_id,
                )
                workflow_proposals = self._workflow_learner.discover_and_propose_workflows(
                    user_id=user_id,
                    source_task_id=task_id,
                )

            strategy_proposals = self._strategy_optimizer.propose_strategy_recommendations(
                source_task_id=task_id,
                source_feedback_id=feedback_id,
            )

            for p in skill_proposals + strategy_proposals + workflow_proposals:
                if user_id and not p.user_id:
                    p.user_id = user_id

            summary = (
                f"validated={exp_score.is_validated_for_learning}, "
                f"skill_proposals={len(skill_proposals)}, "
                f"workflow_proposals={len(workflow_proposals)}, "
                f"strategy_proposals={len(strategy_proposals)}"
            )
            run_record = LearningRunModel(
                user_id=user_id,
                idempotency_key=idempotency_key,
                task_id=task_id,
                feedback_id=feedback_id,
                outcome_summary=summary,
            )
            self._db.add(run_record)
            self._db.commit()
            logger.info(
                "Completed learning cycle: idempotency_key=%s run_id=%s summary=(%s)",
                idempotency_key,
                run_record.id,
                summary,
            )

            return {
                "skipped": False,
                "run_id": run_record.id,
                "feedback_signal": feedback_signal.model_dump() if feedback_signal else None,
                "experience_score": exp_score.model_dump(),
                "proposals_created": len(skill_proposals) + len(strategy_proposals) + len(workflow_proposals),
            }
        except Exception as exc:
            self._db.rollback()
            logger.warning("Optional learning cycle failed for %s: %s", idempotency_key, exc)
            return {"skipped": False, "error": str(exc)}

    def list_proposals(
        self,
        status: Optional[str] = None,
        artifact_type: Optional[str] = None,
        user_id: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> Tuple[List[LearningProposalModel], int]:
        q = self._db.query(LearningProposalModel)
        if user_id is not None:
            q = q.filter(LearningProposalModel.user_id == user_id)
        if status:
            q = q.filter(LearningProposalModel.status == status)
        if artifact_type:
            q = q.filter(LearningProposalModel.artifact_type == artifact_type)
        total = q.count()
        items = (
            q.order_by(desc(LearningProposalModel.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )
        return items, int(total)

    def get_proposal(
        self, proposal_id: str, user_id: Optional[str] = None
    ) -> LearningProposalModel:
        q = self._db.query(LearningProposalModel).filter(
            LearningProposalModel.id == proposal_id
        )
        if user_id is not None:
            q = q.filter(LearningProposalModel.user_id == user_id)
        row = q.first()
        if not row:
            raise LearningNotFoundError(f"Proposal '{proposal_id}' not found.")
        return row

    def approve_proposal(
        self, proposal_id: str, reviewed_by: str, notes: Optional[str] = None
    ) -> LearningProposalModel:
        proposal = self.get_proposal(proposal_id)
        if proposal.status != "pending":
            raise LearningStateError(
                f"Only pending proposals can be approved (current status: '{proposal.status}')."
            )
        proposal.status = "approved"
        proposal.reviewed_by = reviewed_by
        proposal.review_notes = notes
        proposal.reviewed_at = datetime.now(timezone.utc)
        self._db.commit()
        self._db.refresh(proposal)
        self._audit.record_event(
            event_type="learning.proposal.approved",
            resource_type="learning_proposal",
            resource_id=proposal.id,
            action="approve",
            outcome="success",
            metadata={"artifact_key": proposal.artifact_key, "reviewed_by": reviewed_by},
        )
        logger.info(
            "Approved learning proposal: proposal_id=%s key=%s reviewed_by=%s",
            proposal.id,
            proposal.artifact_key,
            reviewed_by,
        )
        return proposal

    def reject_proposal(
        self, proposal_id: str, reviewed_by: str, notes: Optional[str] = None
    ) -> LearningProposalModel:
        proposal = self.get_proposal(proposal_id)
        if proposal.status not in ("pending", "approved"):
            raise LearningStateError(
                f"Cannot reject proposal in status '{proposal.status}'."
            )
        proposal.status = "rejected"
        proposal.reviewed_by = reviewed_by
        proposal.review_notes = notes
        proposal.reviewed_at = datetime.now(timezone.utc)
        self._db.commit()
        self._db.refresh(proposal)
        self._audit.record_event(
            event_type="learning.proposal.approved",
            resource_type="learning_proposal",
            resource_id=proposal.id,
            action="approve",
            outcome="success",
            metadata={"artifact_key": proposal.artifact_key, "reviewed_by": reviewed_by},
        )
        logger.info(
            "Rejected learning proposal: proposal_id=%s key=%s reviewed_by=%s",
            proposal.id,
            proposal.artifact_key,
            reviewed_by,
        )
        return proposal

    def activate_proposal(
        self, proposal_id: str, activated_by: str
    ) -> Tuple[LearningProposalModel, LearningVersionModel]:
        """Activate an explicitly approved proposal as a new LearningVersionModel."""
        proposal = self.get_proposal(proposal_id)
        if proposal.artifact_type not in SUPPORTED_ARTIFACT_TYPES:
            raise LearningStateError(
                f"Unsupported artifact_type '{proposal.artifact_type}'."
            )
        if proposal.status != "approved":
            raise LearningStateError(
                f"Proposal must be 'approved' before activation (current status: '{proposal.status}')."
            )

        try:
            existing_versions = (
                self._db.query(LearningVersionModel)
                .filter(
                    LearningVersionModel.artifact_type == proposal.artifact_type,
                    LearningVersionModel.artifact_key == proposal.artifact_key,
                )
                .order_by(desc(LearningVersionModel.version))
                .all()
            )
            next_version = (existing_versions[0].version + 1) if existing_versions else 1
            active_prev = next((v for v in existing_versions if v.is_active), None)
            parent_id = active_prev.id if active_prev else (
                existing_versions[0].id if existing_versions else None
            )

            for row in existing_versions:
                if row.is_active:
                    row.is_active = False
                    row.status = "superseded"

            now = datetime.now(timezone.utc)
            payload = dict(proposal.payload_json or {})
            payload["is_approved"] = True

            version_row = LearningVersionModel(
                user_id=proposal.user_id,
                is_global=False,
                artifact_type=proposal.artifact_type,
                artifact_key=proposal.artifact_key,
                version=next_version,
                parent_version_id=parent_id,
                proposal_id=proposal.id,
                payload_json=payload,
                confidence_score=proposal.confidence_score,
                is_active=True,
                status="active",
                approved_by=proposal.reviewed_by or activated_by,
                approved_at=proposal.reviewed_at or now,
                activated_at=now,
            )
            self._db.add(version_row)
            self._db.flush()

            proposal.status = "activated"
            proposal.activated_at = now
            proposal.learning_version_id = version_row.id

            # If activating a learned workflow proposal, materialize it as a private approved WorkflowModel
            if proposal.artifact_type == "workflow" and proposal.user_id:
                wf_payload = proposal.payload_json or {}
                wf = WorkflowModel(
                    user_id=proposal.user_id,
                    name=str(wf_payload.get("name") or proposal.artifact_key)[:128],
                    description=str(wf_payload.get("description") or proposal.description),
                    current_version=1,
                    is_active=True,
                    is_learned=True,
                    is_approved=True,
                )
                self._db.add(wf)
                self._db.flush()
                self._db.add(
                    WorkflowVersionModel(
                        workflow_id=wf.id,
                        version=1,
                        definition_json={
                            "steps": wf_payload.get("steps", []),
                            "input_schema": {},
                            "output_mapping": {},
                        },
                        is_active=True,
                    )
                )

            self._db.commit()
            self._db.refresh(proposal)
            self._db.refresh(version_row)
            self._audit.record_event(
                event_type="learning.proposal.activated",
                resource_type="learning_version",
                resource_id=version_row.id,
                action="activate",
                outcome="success",
                metadata={"proposal_id": proposal.id, "key": version_row.artifact_key},
            )
            logger.info(
                "Activated proposal: proposal_id=%s version_id=%s type=%s key=%s v%s",
                proposal.id,
                version_row.id,
                version_row.artifact_type,
                version_row.artifact_key,
                version_row.version,
            )
            return proposal, version_row
        except Exception as exc:
            self._db.rollback()
            logger.error("Failed to activate proposal %s: %s", proposal_id, exc)
            raise

    def list_versions(
        self,
        artifact_type: Optional[str] = None,
        user_id: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> Tuple[List[LearningVersionModel], int]:
        q = self._db.query(LearningVersionModel)
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        if artifact_type:
            q = q.filter(LearningVersionModel.artifact_type == artifact_type)
        total = q.count()
        items = (
            q.order_by(desc(LearningVersionModel.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )
        return items, int(total)

    def get_version(
        self, version_id: str, user_id: Optional[str] = None
    ) -> LearningVersionModel:
        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.id == version_id
        )
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        row = q.first()
        if not row:
            raise LearningNotFoundError(f"Learning version '{version_id}' not found.")
        return row

    def rollback_version(
        self,
        version_id: str,
        reason: str,
        target_version_id: Optional[str] = None,
    ) -> LearningVersionModel:
        """Rollback an active learning version and restore its parent or target version."""
        current = self.get_version(version_id)
        try:
            siblings = (
                self._db.query(LearningVersionModel)
                .filter(
                    LearningVersionModel.artifact_type == current.artifact_type,
                    LearningVersionModel.artifact_key == current.artifact_key,
                )
                .order_by(desc(LearningVersionModel.version))
                .all()
            )
            restore_target = None
            if target_version_id:
                restore_target = next((r for r in siblings if r.id == target_version_id), None)
            elif current.parent_version_id:
                restore_target = next(
                    (r for r in siblings if r.id == current.parent_version_id), None
                )
            else:
                older = [r for r in siblings if r.version < current.version]
                restore_target = older[0] if older else None

            current.is_active = False
            current.status = "rolled_back"
            current.rollback_reason = reason

            if current.proposal_id:
                prop = (
                    self._db.query(LearningProposalModel)
                    .filter(LearningProposalModel.id == current.proposal_id)
                    .first()
                )
                if prop:
                    prop.status = "rolled_back"
                    prop.rollback_reason = reason

            if restore_target:
                for row in siblings:
                    if row.id != restore_target.id and row.is_active:
                        row.is_active = False
                        row.status = "superseded"
                restore_target.is_active = True
                restore_target.status = "active"

            self._db.commit()
            self._db.refresh(restore_target or current)
            self._audit.record_event(
                event_type="learning.version.rolled_back",
                resource_type="learning_version",
                resource_id=current.id,
                action="rollback",
                outcome="success",
                metadata={"key": current.artifact_key, "reason": reason},
            )
            logger.info(
                "Rolled back version: rolled_back_id=%s restored_id=%s key=%s",
                current.id,
                restore_target.id if restore_target else None,
                current.artifact_key,
            )
            return restore_target or current
        except Exception as exc:
            self._db.rollback()
            logger.error("Failed to rollback version %s: %s", version_id, exc)
            raise

    def get_strategy_metrics(self) -> List[StrategyMetricsItem]:
        return self._strategy_optimizer.compute_strategy_metrics(limit=40)

    def get_active_strategy_guidance(self) -> List[str]:
        """Return approved, active strategy guidance strings for TaskPlanner."""
        rows = (
            self._db.query(LearningVersionModel)
            .filter(
                LearningVersionModel.artifact_type == "strategy",
                LearningVersionModel.is_active.is_(True),
            )
            .order_by(desc(LearningVersionModel.activated_at))
            .limit(3)
            .all()
        )
        guidance: List[str] = []
        for r in rows:
            text = (r.payload_json or {}).get("planning_guidance")
            if text:
                guidance.append(str(text))
        return guidance

    def get_overview(self, user_id: Optional[str] = None) -> Dict[str, Any]:
        fb_q = self._db.query(FeedbackModel)
        if user_id is not None:
            fb_q = fb_q.filter(FeedbackModel.user_id == user_id)
        feedback_rows = fb_q.order_by(desc(FeedbackModel.created_at)).limit(25).all()

        ver_q = self._db.query(LearningVersionModel)
        if user_id is not None:
            ver_q = ver_q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        version_rows = ver_q.order_by(desc(LearningVersionModel.created_at)).limit(25).all()

        prop_base = self._db.query(func.count(LearningProposalModel.id))
        if user_id is not None:
            prop_base = prop_base.filter(LearningProposalModel.user_id == user_id)

        pending_count = (
            prop_base.filter(LearningProposalModel.status == "pending").scalar() or 0
        )
        approved_count = (
            prop_base.filter(
                LearningProposalModel.status.in_(["approved", "activated"])
            ).scalar()
            or 0
        )
        rejected_count = (
            prop_base.filter(LearningProposalModel.status == "rejected").scalar() or 0
        )

        return {
            "metrics": {
                "pending_proposals": int(pending_count),
                "approved_proposals": int(approved_count),
                "rejected_proposals": int(rejected_count),
                "total_versions": len(version_rows),
            },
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
                    "status": v.status,
                    "rollback_reason": v.rollback_reason,
                    "created_at": v.created_at,
                }
                for v in version_rows
            ],
            "subsystems": {
                "feedback_processor": {
                    "status": "implemented",
                    "interface": "PostgresFeedbackProcessor",
                    "description": "Normalizes user ratings and corrections into confidence-weighted signals.",
                },
                "experience_evaluator": {
                    "status": "implemented",
                    "interface": "PostgresExperienceEvaluator",
                    "description": "Evaluates task outcomes, reflections, and feedback for learning eligibility.",
                },
                "skill_learner": {
                    "status": "implemented",
                    "interface": "PostgresSkillLearner",
                    "description": "Proposes pending declarative skills from recurring validated episodes.",
                },
                "strategy_optimizer": {
                    "status": "implemented",
                    "interface": "PostgresStrategyOptimizer",
                    "description": "Tracks strategy performance and recommends pending planning improvements.",
                },
            },
        }

    def get_lifecycle_overview(
        self,
        user_id: Optional[str] = None,
        is_admin: bool = False,
        limit: int = 25,
    ) -> Dict[str, Any]:
        """Return a bounded view of the Phase 10 controlled self-improvement lifecycle."""
        from app.db.models import AuditLogModel
        from app.learning.failure_learner import FailureLearner
        from app.memory.procedural import PostgresProceduralMemory

        scoped_uid = None if is_admin else user_id
        proposals, _ = self.list_proposals(user_id=scoped_uid, limit=limit)
        versions, _ = self.list_versions(user_id=scoped_uid, limit=limit)
        proc_diag = PostgresProceduralMemory(self._db).get_diagnostics(
            user_id=user_id, is_admin=is_admin
        )
        failures = FailureLearner(self._db).list_failure_patterns(user_id=user_id, limit=limit)

        reg_q = self._db.query(AuditLogModel).filter(
            AuditLogModel.event_type == "regression_report"
        )
        if not is_admin and user_id is not None:
            reg_q = reg_q.filter(AuditLogModel.actor_user_id == user_id)
        reg_rows = reg_q.order_by(desc(AuditLogModel.created_at)).limit(10).all()

        return {
            "proposals": [
                {
                    "id": p.id,
                    "artifact_type": p.artifact_type,
                    "artifact_key": p.artifact_key,
                    "title": p.title,
                    "status": p.status,
                    "proposed_version": p.proposed_version,
                    "confidence_score": p.confidence_score,
                    "evidence_count": p.evidence_count,
                    "supporting_episode_ids": p.supporting_episode_ids or [],
                    "evidence_summary": p.evidence_summary_json or {},
                    "reviewed_by": p.reviewed_by,
                    "created_at": p.created_at,
                }
                for p in proposals
            ],
            "versions": [
                {
                    "id": v.id,
                    "artifact_type": v.artifact_type,
                    "artifact_key": v.artifact_key,
                    "version": v.version,
                    "parent_version_id": v.parent_version_id,
                    "is_active": v.is_active,
                    "status": v.status,
                    "confidence_score": v.confidence_score,
                    "activated_by": v.activated_by,
                    "activated_at": v.activated_at,
                    "rollback_reason": v.rollback_reason,
                }
                for v in versions
            ],
            "procedure_diagnostics": proc_diag,
            "failure_patterns": failures,
            "baseline_comparisons": [
                {
                    "report_id": r.id,
                    "verdict": (r.metadata_json or {}).get("verdict"),
                    "comparable": (r.metadata_json or {}).get("comparable"),
                    "overall_score_delta": (r.metadata_json or {}).get("overall_score_delta"),
                    "created_at": r.created_at,
                }
                for r in reg_rows
            ],
        }
