"""PostgreSQL-backed Episodic Memory implementation."""

from abc import abstractmethod
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import EpisodicMemoryModel
from app.memory.base import BaseMemoryStore, MemoryItem, MemoryQuery

logger = get_logger(__name__)


class EpisodeRecord(BaseModel):
    """Structured representation of a persisted task episode."""

    id: Optional[str] = None
    user_id: Optional[str] = None
    task_id: str
    session_id: str
    goal: str
    plan_summary: str
    outcome: str  # completed | failed | awaiting_approval
    final_response_summary: Optional[str] = None
    evaluation_json: Optional[Dict[str, Any]] = None
    reflection_json: Optional[Dict[str, Any]] = None
    feedback_summary: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class EpisodicMemoryInterface(BaseMemoryStore):
    """Interface for episodic memory."""

    @abstractmethod
    def record_episode(self, episode: EpisodeRecord) -> str:
        """Persist or update a structured task episode by task_id."""

    @abstractmethod
    def get_recent_episodes(
        self, session_id: Optional[str] = None, limit: int = 10, offset: int = 0
    ) -> List[EpisodeRecord]:
        """Return recent task episodes."""


class PostgresEpisodicMemory(EpisodicMemoryInterface):
    """PostgreSQL-backed episodic memory store using SQLAlchemy 2.0."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def store(self, item: MemoryItem) -> str:
        """Store a generic MemoryItem as an episodic record if task_id and session_id are present."""
        if not item.task_id or not item.session_id:
            raise ValueError("Episodic memory items require both task_id and session_id.")
        episode = EpisodeRecord(
            user_id=item.user_id,
            task_id=item.task_id,
            session_id=item.session_id,
            goal=item.metadata.get("goal", item.content),
            plan_summary=item.metadata.get("plan_summary", ""),
            outcome=item.metadata.get("outcome", "completed"),
            final_response_summary=item.content,
            evaluation_json=item.metadata.get("evaluation_json"),
            reflection_json=item.metadata.get("reflection_json"),
        )
        return self.record_episode(episode)

    def retrieve(self, query: MemoryQuery) -> List[MemoryItem]:
        """Retrieve relevant episodic memories for prompt context using keyword filters."""
        episodes, _ = self.search_episodes(
            user_id=query.user_id,
            session_id=query.session_id,
            query_text=query.query_text,
            limit=query.top_k,
            offset=0,
        )
        # If session-scoped search returned nothing, fall back to user-scoped cross-session episodes
        if not episodes and query.session_id and query.query_text.strip():
            episodes, _ = self.search_episodes(
                user_id=query.user_id,
                session_id=None,
                query_text=query.query_text,
                limit=query.top_k,
                offset=0,
            )

        items: List[MemoryItem] = []
        for ep in episodes:
            summary_text = (
                f"Goal: {ep.goal} | Outcome: {ep.outcome} | "
                f"Plan: {ep.plan_summary}"
            )
            if ep.final_response_summary:
                summary_text += f" | Result: {ep.final_response_summary}"
            items.append(
                MemoryItem(
                    id=ep.id or ep.task_id,
                    memory_type="episodic",
                    content=summary_text,
                    session_id=ep.session_id,
                    task_id=ep.task_id,
                    metadata={
                        "outcome": ep.outcome,
                        "evaluation_json": ep.evaluation_json,
                        "reflection_json": ep.reflection_json,
                    },
                )
            )
        return items

    def clear(self, session_id: Optional[str] = None) -> int:
        """Clear episodes (optionally scoped to a session) in a safe transaction."""
        try:
            q = self._db.query(EpisodicMemoryModel)
            if session_id:
                q = q.filter(EpisodicMemoryModel.session_id == session_id)
            deleted = q.delete(synchronize_session=False)
            self._db.commit()
            return int(deleted)
        except Exception as exc:
            self._db.rollback()
            logger.error("Failed to clear episodic memory: %s", exc)
            raise

    def record_episode(self, episode: EpisodeRecord) -> str:
        """Create or update an episodic record keyed by unique task_id."""
        try:
            existing = (
                self._db.query(EpisodicMemoryModel)
                .filter(EpisodicMemoryModel.task_id == episode.task_id)
                .first()
            )
            if existing:
                existing.goal = episode.goal
                existing.plan_summary = episode.plan_summary
                existing.outcome = episode.outcome
                existing.final_response_summary = episode.final_response_summary
                existing.evaluation_json = episode.evaluation_json
                existing.reflection_json = episode.reflection_json
                if episode.feedback_summary is not None:
                    existing.feedback_summary = episode.feedback_summary
                self._db.commit()
                self._db.refresh(existing)
                return existing.id

            model = EpisodicMemoryModel(
                user_id=episode.user_id,
                task_id=episode.task_id,
                session_id=episode.session_id,
                goal=episode.goal,
                plan_summary=episode.plan_summary,
                outcome=episode.outcome,
                final_response_summary=episode.final_response_summary,
                evaluation_json=episode.evaluation_json,
                reflection_json=episode.reflection_json,
                feedback_summary=episode.feedback_summary,
            )
            self._db.add(model)
            self._db.commit()
            self._db.refresh(model)
            return model.id
        except Exception as exc:
            self._db.rollback()
            logger.error("Failed to record episode for task %s: %s", episode.task_id, exc)
            raise

    def update_feedback_summary(self, task_id: str, feedback_summary: str) -> None:
        """Attach user feedback summary to an existing episode if present."""
        try:
            existing = (
                self._db.query(EpisodicMemoryModel)
                .filter(EpisodicMemoryModel.task_id == task_id)
                .first()
            )
            if existing:
                existing.feedback_summary = feedback_summary
                self._db.commit()
        except Exception as exc:
            self._db.rollback()
            logger.warning("Failed to update episode feedback summary: %s", exc)

    def get_by_id(
        self, episode_id: str, user_id: Optional[str] = None
    ) -> Optional[EpisodeRecord]:
        q = self._db.query(EpisodicMemoryModel).filter(
            EpisodicMemoryModel.id == episode_id
        )
        if user_id is not None:
            q = q.filter(EpisodicMemoryModel.user_id == user_id)
        row = q.first()
        return EpisodeRecord.model_validate(row) if row else None

    def get_by_task_id(
        self, task_id: str, user_id: Optional[str] = None
    ) -> Optional[EpisodeRecord]:
        q = self._db.query(EpisodicMemoryModel).filter(
            EpisodicMemoryModel.task_id == task_id
        )
        if user_id is not None:
            q = q.filter(EpisodicMemoryModel.user_id == user_id)
        row = q.first()
        return EpisodeRecord.model_validate(row) if row else None

    def get_recent_episodes(
        self, session_id: Optional[str] = None, limit: int = 10, offset: int = 0
    ) -> List[EpisodeRecord]:
        items, _ = self.search_episodes(
            session_id=session_id, limit=limit, offset=offset
        )
        return items

    def search_episodes(
        self,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        outcome: Optional[str] = None,
        query_text: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Tuple[List[EpisodeRecord], int]:
        """Search and paginate episodes using PostgreSQL filters."""
        q = self._db.query(EpisodicMemoryModel)

        if user_id is not None:
            q = q.filter(EpisodicMemoryModel.user_id == user_id)
        if session_id:
            q = q.filter(EpisodicMemoryModel.session_id == session_id)
        if outcome:
            q = q.filter(EpisodicMemoryModel.outcome == outcome)
        if query_text and query_text.strip():
            tokens = [t.strip() for t in query_text.strip().split() if len(t.strip()) >= 3]
            if tokens:
                conditions = [
                    or_(
                        EpisodicMemoryModel.goal.ilike(f"%{tok}%"),
                        EpisodicMemoryModel.plan_summary.ilike(f"%{tok}%"),
                    )
                    for tok in tokens[:5]
                ]
                q = q.filter(or_(*conditions))
            else:
                q = q.filter(EpisodicMemoryModel.goal.ilike(f"%{query_text.strip()}%"))

        total = q.count()
        rows = (
            q.order_by(desc(EpisodicMemoryModel.updated_at))
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [EpisodeRecord.model_validate(r) for r in rows], int(total)

    def get_stats(
        self, session_id: Optional[str] = None, user_id: Optional[str] = None
    ) -> Dict[str, int]:
        """Return total, successful, failed, and awaiting_approval episode counts."""
        base = self._db.query(EpisodicMemoryModel)
        if user_id is not None:
            base = base.filter(EpisodicMemoryModel.user_id == user_id)
        if session_id:
            base = base.filter(EpisodicMemoryModel.session_id == session_id)

        total = base.with_entities(func.count(EpisodicMemoryModel.id)).scalar() or 0
        completed = (
            base.filter(EpisodicMemoryModel.outcome == "completed")
            .with_entities(func.count(EpisodicMemoryModel.id))
            .scalar()
            or 0
        )
        failed = (
            base.filter(EpisodicMemoryModel.outcome == "failed")
            .with_entities(func.count(EpisodicMemoryModel.id))
            .scalar()
            or 0
        )
        awaiting = (
            base.filter(EpisodicMemoryModel.outcome == "awaiting_approval")
            .with_entities(func.count(EpisodicMemoryModel.id))
            .scalar()
            or 0
        )
        return {
            "total_episodes": int(total),
            "successful_episodes": int(completed),
            "failed_episodes": int(failed),
            "awaiting_approval_episodes": int(awaiting),
        }
