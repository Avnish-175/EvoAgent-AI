"""Skill Learner: proposes declarative, pending-review skills from validated episodes."""

from abc import ABC, abstractmethod
from collections import defaultdict
import re
from typing import Dict, List, Optional, Set

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import (
    EpisodicMemoryModel,
    LearningProposalModel,
    LearningVersionModel,
    TaskModel,
)
from app.learning.base import LearningArtifactVersion

logger = get_logger(__name__)

_MIN_EVIDENCE_EPISODES = 2


def _normalize_keywords(text: str) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    stop = {"the", "and", "for", "with", "that", "this", "from", "into", "what", "how"}
    return {w for w in words if len(w) >= 3 and w not in stop}


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class SkillLearnerInterface(ABC):
    """Derives and versions reusable skills without modifying agent source code."""

    @abstractmethod
    def propose_skill_update(
        self, skill_key: str, evidence_task_id: str
    ) -> Optional[LearningArtifactVersion]:
        """Propose a new versioned skill artifact."""

    @abstractmethod
    def rollback_skill(self, version_id: str, reason: str) -> bool:
        """Revert a skill version to its parent version."""


class PostgresSkillLearner(SkillLearnerInterface):
    """Generates pending declarative skill proposals from recurring validated episodes."""

    def __init__(self, db: Session, min_evidence: int = _MIN_EVIDENCE_EPISODES) -> None:
        self._db = db
        self._min_evidence = min_evidence

    def discover_and_propose_skills(
        self,
        source_task_id: Optional[str] = None,
        source_feedback_id: Optional[str] = None,
    ) -> List[LearningProposalModel]:
        """Inspect bounded recent completed episodes and propose non-duplicate declarative skills."""
        episodes = (
            self._db.query(EpisodicMemoryModel)
            .filter(EpisodicMemoryModel.outcome == "completed")
            .order_by(desc(EpisodicMemoryModel.updated_at))
            .limit(30)
            .all()
        )
        if len(episodes) < self._min_evidence:
            return []

        # Group episodes by primary plan/tool pattern
        buckets: Dict[str, List[EpisodicMemoryModel]] = defaultdict(list)
        for ep in episodes:
            eval_json = ep.evaluation_json or {}
            if not eval_json.get("task_succeeded", False):
                continue
            tokens = sorted(list(_normalize_keywords(ep.goal)))[:3]
            if not tokens:
                continue
            bucket_key = "_".join(tokens)
            buckets[bucket_key].append(ep)

        existing_versions = (
            self._db.query(LearningVersionModel)
            .filter(LearningVersionModel.artifact_type.in_(["skill", "procedure"]))
            .all()
        )
        existing_proposals = (
            self._db.query(LearningProposalModel)
            .filter(
                LearningProposalModel.artifact_type == "skill",
                LearningProposalModel.status.in_(["pending", "approved", "activated"]),
            )
            .all()
        )

        existing_keys = {v.artifact_key for v in existing_versions} | {
            p.artifact_key for p in existing_proposals
        }
        existing_token_sets = [
            _normalize_keywords(
                f"{p.artifact_key} {p.description}"
            )
            for p in existing_proposals
        ] + [
            _normalize_keywords(
                f"{v.artifact_key} {(v.payload_json or {}).get('description', '')}"
            )
            for v in existing_versions
        ]

        created_proposals: List[LearningProposalModel] = []
        for skill_key, group in buckets.items():
            if len(group) < self._min_evidence:
                continue
            if skill_key in existing_keys:
                continue

            sample_goal = group[0].goal
            candidate_tokens = _normalize_keywords(f"{skill_key} {sample_goal}")
            if any(_jaccard(candidate_tokens, ext) >= 0.65 for ext in existing_token_sets):
                continue

            # Extract declarative steps from the most recent validated task in the group
            latest_task = (
                self._db.query(TaskModel)
                .filter(TaskModel.id == group[0].task_id)
                .first()
            )
            plan_steps = (latest_task.plan_json if latest_task else None) or []
            declarative_steps = [
                f"[{s.get('action_type', 'reasoning')}] {s.get('description', '')}".strip()
                for s in plan_steps[:6]
                if isinstance(s, dict) and s.get("description")
            ]
            if not declarative_steps:
                declarative_steps = [
                    step.strip()
                    for step in group[0].plan_summary.split(";")
                    if step.strip()
                ][:6]

            if not declarative_steps:
                continue

            episode_ids = [ep.id for ep in group[:10]]
            confidence = round(min(0.92, 0.5 + 0.1 * len(group)), 3)

            proposal = LearningProposalModel(
                artifact_type="skill",
                artifact_key=skill_key[:128],
                title=f"Declarative Skill: {skill_key.replace('_', ' ').title()}",
                description=(
                    f"Recurring validated workflow observed across {len(group)} completed episodes "
                    f"(e.g., '{sample_goal[:120]}')."
                ),
                proposed_version=1,
                status="pending",  # Never automatically active
                confidence_score=confidence,
                evidence_count=len(group),
                supporting_episode_ids=episode_ids,
                evidence_summary_json={
                    "sample_goals": [ep.goal[:140] for ep in group[:3]],
                    "evidence_count": len(group),
                },
                payload_json={
                    "procedure_key": skill_key[:128],
                    "name": skill_key.replace("_", " ").title(),
                    "description": f"Reusable declarative steps for goals like: {sample_goal[:160]}",
                    "applicable_task_types": sorted(list(candidate_tokens))[:5],
                    "steps_template": declarative_steps,
                },
                source_task_id=source_task_id,
                source_feedback_id=source_feedback_id,
            )
            self._db.add(proposal)
            created_proposals.append(proposal)
            existing_keys.add(skill_key)
            existing_token_sets.append(candidate_tokens)

        if created_proposals:
            self._db.commit()
            for p in created_proposals:
                self._db.refresh(p)

        return created_proposals

    def propose_skill_update(
        self, skill_key: str, evidence_task_id: str
    ) -> Optional[LearningArtifactVersion]:
        """Propose a skill update if sufficient validated evidence exists."""
        proposals = self.discover_and_propose_skills(source_task_id=evidence_task_id)
        if not proposals:
            return None
        first = proposals[0]
        return LearningArtifactVersion(
            id=first.id,
            artifact_type="skill",
            artifact_key=first.artifact_key,
            version=first.proposed_version,
            payload=first.payload_json,
            confidence_score=first.confidence_score,
            is_active=False,
        )

    def rollback_skill(self, version_id: str, reason: str) -> bool:
        """Revert an active skill version to its parent version."""
        target = (
            self._db.query(LearningVersionModel)
            .filter(LearningVersionModel.id == version_id)
            .first()
        )
        if not target:
            return False

        try:
            siblings = (
                self._db.query(LearningVersionModel)
                .filter(
                    LearningVersionModel.artifact_type == target.artifact_type,
                    LearningVersionModel.artifact_key == target.artifact_key,
                )
                .all()
            )
            for row in siblings:
                if row.is_active:
                    row.is_active = False
                    row.status = "rolled_back"
                    row.rollback_reason = reason

            restore_row = None
            if target.parent_version_id:
                restore_row = next(
                    (r for r in siblings if r.id == target.parent_version_id), None
                )
            if restore_row:
                restore_row.is_active = True
                restore_row.status = "active"

            self._db.commit()
            return True
        except Exception as exc:
            self._db.rollback()
            logger.error("Skill rollback failed for %s: %s", version_id, exc)
            return False
