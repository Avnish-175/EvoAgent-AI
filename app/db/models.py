"""SQLAlchemy ORM models for tasks, sessions, execution logs, feedback, and versioned learning."""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class SessionModel(Base):
    """Represents a user conversation/interaction session."""

    __tablename__ = "agent_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EpisodicMemoryModel(Base):
    """Persistent episodic memory record linked 1-to-1 with a task."""

    __tablename__ = "episodic_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("agent_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    plan_summary: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    final_response_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    reflection_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    feedback_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    task: Mapped["TaskModel"] = relationship(back_populates="episode")
    session: Mapped["SessionModel"] = relationship(back_populates="episodes")


Index(
    "ix_learning_versions_type_key_version",
    LearningVersionModel.artifact_type,
    LearningVersionModel.artifact_key,
    LearningVersionModel.version,
)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    messages: Mapped[List["ConversationMessageModel"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    tasks: Mapped[List["TaskModel"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    episodes: Mapped[List["EpisodicMemoryModel"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )


class ConversationMessageModel(Base):
    """Stores session-based conversation state."""

    __tablename__ = "conversation_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agent_sessions.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # user | assistant | system
    content: Mapped[str] = mapped_column(Text, nullable=False)
    task_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EpisodicMemoryModel(Base):
    """Persistent episodic memory record linked 1-to-1 with a task."""

    __tablename__ = "episodic_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("agent_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    plan_summary: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    final_response_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    reflection_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    feedback_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    task: Mapped["TaskModel"] = relationship(back_populates="episode")
    session: Mapped["SessionModel"] = relationship(back_populates="episodes")


Index(
    "ix_learning_versions_type_key_version",
    LearningVersionModel.artifact_type,
    LearningVersionModel.artifact_key,
    LearningVersionModel.version,
)

    session: Mapped["SessionModel"] = relationship(back_populates="messages")


class TaskModel(Base):
    """Represents a natural-language task submitted to EvoAgent AI."""

    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agent_sessions.id", ondelete="CASCADE"), index=True
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="created", index=True
    )  # created | running | completed | failed | awaiting_approval
    plan_json: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSONB, nullable=True)
    final_response: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    reflection_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    model_used: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EpisodicMemoryModel(Base):
    """Persistent episodic memory record linked 1-to-1 with a task."""

    __tablename__ = "episodic_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("agent_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    plan_summary: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    final_response_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    reflection_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    feedback_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    task: Mapped["TaskModel"] = relationship(back_populates="episode")
    session: Mapped["SessionModel"] = relationship(back_populates="episodes")


Index(
    "ix_learning_versions_type_key_version",
    LearningVersionModel.artifact_type,
    LearningVersionModel.artifact_key,
    LearningVersionModel.version,
)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    session: Mapped["SessionModel"] = relationship(back_populates="tasks")
    execution_logs: Mapped[List["ExecutionLogModel"]] = relationship(
        back_populates="task", cascade="all, delete-orphan", order_by="ExecutionLogModel.step_index"
    )
    feedback_items: Mapped[List["FeedbackModel"]] = relationship(
        back_populates="task", cascade="all, delete-orphan"
    )
    episode: Mapped[Optional["EpisodicMemoryModel"]] = relationship(
        back_populates="task", cascade="all, delete-orphan", uselist=False
    )


class ExecutionLogModel(Base):
    """Preserved immutable execution log entry for a task step."""

    __tablename__ = "execution_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    step_index: Mapped[int] = mapped_column(Integer, default=0)
    phase: Mapped[str] = mapped_column(
        String(64), nullable=False
    )  # planner | executor | evaluator | reflection | tool_call | safety
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # success | failed | blocked
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EpisodicMemoryModel(Base):
    """Persistent episodic memory record linked 1-to-1 with a task."""

    __tablename__ = "episodic_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("agent_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    plan_summary: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    final_response_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    reflection_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    feedback_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    task: Mapped["TaskModel"] = relationship(back_populates="episode")
    session: Mapped["SessionModel"] = relationship(back_populates="episodes")


Index(
    "ix_learning_versions_type_key_version",
    LearningVersionModel.artifact_type,
    LearningVersionModel.artifact_key,
    LearningVersionModel.version,
)

    task: Mapped["TaskModel"] = relationship(back_populates="execution_logs")


class FeedbackModel(Base):
    """User feedback on task execution for future learning phases."""

    __tablename__ = "task_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    rating: Mapped[int] = mapped_column(Integer, nullable=False)  # 1 to 5
    is_helpful: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    correction: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EpisodicMemoryModel(Base):
    """Persistent episodic memory record linked 1-to-1 with a task."""

    __tablename__ = "episodic_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("agent_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    plan_summary: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    final_response_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    reflection_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    feedback_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    task: Mapped["TaskModel"] = relationship(back_populates="episode")
    session: Mapped["SessionModel"] = relationship(back_populates="episodes")


Index(
    "ix_learning_versions_type_key_version",
    LearningVersionModel.artifact_type,
    LearningVersionModel.artifact_key,
    LearningVersionModel.version,
)

    task: Mapped["TaskModel"] = relationship(back_populates="feedback_items")


class LearningVersionModel(Base):
    """Versioned and reversible learning state (skills, strategies, prompts) for Phase 2+."""

    __tablename__ = "learning_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    artifact_type: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )  # skill | strategy | procedural_rule
    artifact_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_version_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    payload_json: Mapped[Dict[str, Any]] = mapped_column(JSONB, default=dict)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    rollback_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EpisodicMemoryModel(Base):
    """Persistent episodic memory record linked 1-to-1 with a task."""

    __tablename__ = "episodic_memories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("agent_sessions.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    plan_summary: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    final_response_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evaluation_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    reflection_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    feedback_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    task: Mapped["TaskModel"] = relationship(back_populates="episode")
    session: Mapped["SessionModel"] = relationship(back_populates="episodes")


Index(
    "ix_learning_versions_type_key_version",
    LearningVersionModel.artifact_type,
    LearningVersionModel.artifact_key,
    LearningVersionModel.version,
)
