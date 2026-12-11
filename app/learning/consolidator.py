"""Experience Consolidator (Phase 5.3): converts repeated validated episodes into provenance-tracked insights."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import ConsolidatedKnowledgeModel, EpisodicMemoryModel
from app.memory.base import MemoryItem
from app.memory.semantic import SemanticMemoryStore

logger = get_logger(__name__)

_STOPWORDS: Set[str] = {
    "the", "and", "for", "with", "that", "this", "from", "into", "what", "how", "are", "was"
}


def _keywords(text: str) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if len(w) >= 3 and w not in _STOPWORDS}


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class ExperienceConsolidator:
    """Consolidates recurring episodic patterns into PostgreSQL provenance + optional ChromaDB vectors."""

    def __init__(
        self,
        db: Session,
        semantic_memory: Optional[SemanticMemoryStore] = None,
        min_evidence: int = 2,
    ) -> None:
        self._db = db
        self._semantic = semantic_memory
        self._min_evidence = min_evidence

    def consolidate_recent(
        self,
        since: Optional[datetime] = None,
        lookback_days: int = 7,
        batch_size: int = 20,
    ) -> Dict[str, Any]:
        """Analyze a bounded batch of recent episodes and produce non-duplicate consolidated insights."""
        cutoff = since or (datetime.now(timezone.utc) - timedelta(days=lookback_days))
        episodes = (
            self._db.query(EpisodicMemoryModel)
            .filter(EpisodicMemoryModel.updated_at >= cutoff)
            .order_by(desc(EpisodicMemoryModel.updated_at))
            .limit(batch_size)
            .all()
        )
        if not episodes:
            return {
                "episodes_scanned": 0,
                "insights_created": 0,
                "insights_updated": 0,
                "contradictions_detected": 0,
            }

        # Group by (user_id, normalized topic key) to preserve strict user isolation
        topic_groups: Dict[tuple, List[EpisodicMemoryModel]] = defaultdict(list)
        for ep in episodes:
            tokens = sorted(list(_keywords(ep.goal)))[:3]
            if not tokens:
                continue
            topic_groups[(ep.user_id, "_".join(tokens))].append(ep)

        existing_records = self._db.query(ConsolidatedKnowledgeModel).all()
        existing_by_key = {r.knowledge_key: r for r in existing_records}

        created = 0
        updated = 0
        contradictions = 0

        for (uid, topic_key), group in topic_groups.items():
            user_prefix = f"u:{uid}:" if uid else "g:"
            completed_eps = [
                e for e in group
                if e.outcome == "completed"
                and bool((e.evaluation_json or {}).get("task_succeeded", False))
            ]
            failed_eps = [e for e in group if e.outcome == "failed"]

            has_contradiction = len(completed_eps) >= 1 and len(failed_eps) >= 1

            if len(completed_eps) >= self._min_evidence:
                res = self._upsert_insight(
                    knowledge_key=f"{user_prefix}success:{topic_key}",
                    knowledge_type="success_pattern",
                    group=completed_eps,
                    has_contradiction=has_contradiction,
                    contradiction_note=(
                        f"Mixed outcomes observed: {len(completed_eps)} succeeded vs {len(failed_eps)} failed."
                        if has_contradiction
                        else None
                    ),
                    existing_by_key=existing_by_key,
                    existing_records=existing_records,
                )
                if res == "created":
                    created += 1
                elif res == "updated":
                    updated += 1
                if has_contradiction:
                    contradictions += 1

            if len(failed_eps) >= self._min_evidence:
                res = self._upsert_insight(
                    knowledge_key=f"{user_prefix}failure:{topic_key}",
                    knowledge_type="failure_cause",
                    group=failed_eps,
                    has_contradiction=has_contradiction,
                    contradiction_note=(
                        f"Mixed outcomes observed: {len(completed_eps)} succeeded vs {len(failed_eps)} failed."
                        if has_contradiction
                        else None
                    ),
                    existing_by_key=existing_by_key,
                    existing_records=existing_records,
                )
                if res == "created":
                    created += 1
                elif res == "updated":
                    updated += 1
                if has_contradiction:
                    contradictions += 1

        self._db.commit()
        logger.info(
            "Consolidation complete: scanned=%s created=%s updated=%s contradictions=%s",
            len(episodes),
            created,
            updated,
            contradictions,
        )
        return {
            "episodes_scanned": len(episodes),
            "insights_created": created,
            "insights_updated": updated,
            "contradictions_detected": contradictions,
        }

    def _upsert_insight(
        self,
        knowledge_key: str,
        knowledge_type: str,
        group: List[EpisodicMemoryModel],
        has_contradiction: bool,
        contradiction_note: Optional[str],
        existing_by_key: Dict[str, ConsolidatedKnowledgeModel],
        existing_records: List[ConsolidatedKnowledgeModel],
    ) -> str:
        episode_ids = [e.id for e in group]
        sample_goal = group[0].goal[:140]
        sample_plan = group[0].plan_summary[:180]
        confidence = round(min(0.95, 0.45 + (0.12 * len(group))), 3)
        if has_contradiction:
            confidence = round(min(confidence, 0.5), 3)

        if has_contradiction:
            status = "contradictory"
        elif confidence < 0.6:
            status = "low_confidence"
        else:
            status = "verified"

        if knowledge_type == "success_pattern":
            insight_text = (
                f"Validated approach for '{sample_goal}': {sample_plan} "
                f"(observed across {len(group)} episodes)."
            )
        else:
            insight_text = (
                f"Recurring failure pattern for '{sample_goal}': {sample_plan} "
                f"(observed across {len(group)} failed episodes)."
            )

        existing = existing_by_key.get(knowledge_key)
        if existing:
            merged_ids = list(dict.fromkeys((existing.supporting_episode_ids or []) + episode_ids))
            existing.supporting_episode_ids = merged_ids
            existing.evidence_count = len(merged_ids)
            existing.confidence_score = confidence
            if has_contradiction:
                existing.verification_status = "contradictory"
                existing.contradiction_notes = contradiction_note
            return "updated"

        # Near-duplicate guard across existing keys of same type
        new_tokens = _keywords(insight_text)
        for rec in existing_records:
            if rec.knowledge_type == knowledge_type and _jaccard(new_tokens, _keywords(rec.insight_text)) >= 0.75:
                merged_ids = list(dict.fromkeys((rec.supporting_episode_ids or []) + episode_ids))
                rec.supporting_episode_ids = merged_ids
                rec.evidence_count = len(merged_ids)
                return "updated"

        # Check opposite-type contradiction with existing verified knowledge
        opposite_prefix = "failure:" if knowledge_type == "success_pattern" else "success:"
        topic_suffix = knowledge_key.split(":", 1)[1]
        if f"{opposite_prefix}{topic_suffix}" in existing_by_key:
            status = "contradictory"
            contradiction_note = (
                contradiction_note
                or f"Contradicts existing '{opposite_prefix}{topic_suffix}' consolidated record."
            )

        chroma_doc_id: Optional[str] = None
        if status == "verified" and self._semantic is not None:
            try:
                if self._semantic.health_check():
                    chroma_doc_id = self._semantic.store(
                        MemoryItem(
                            id=f"consolidated_{knowledge_key}",
                            memory_type="semantic",
                            content=insight_text,
                            metadata={
                                "source_type": "consolidated_experience",
                                "knowledge_key": knowledge_key,
                                "evidence_count": len(episode_ids),
                                "confidence_score": confidence,
                            },
                        )
                    )
            except Exception as exc:
                logger.warning("ChromaDB unavailable during consolidation (%s)", exc)

        record = ConsolidatedKnowledgeModel(
            user_id=group[0].user_id,
            is_global=False,  # Private user experiences never become globally accessible automatically
            knowledge_key=knowledge_key,
            knowledge_type=knowledge_type,
            source_type="consolidated_experience",
            insight_text=insight_text,
            supporting_episode_ids=episode_ids,
            evidence_count=len(episode_ids),
            confidence_score=confidence,
            verification_status=status,
            contradiction_notes=contradiction_note,
            chroma_document_id=chroma_doc_id,
        )
        self._db.add(record)
        existing_by_key[knowledge_key] = record
        existing_records.append(record)
        return "created"
