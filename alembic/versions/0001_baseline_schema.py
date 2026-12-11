"""Baseline schema for EvoAgent AI (Phases 1.5 & 2).

Revision ID: 0001_baseline_schema
Revises: None
Create Date: 2026-12-11
"""

from typing import Sequence, Set, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_baseline_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> Set[str]:
    if context.is_offline_mode():
        return set()
    bind = op.get_bind()
    return set(sa.inspect(bind).get_table_names())


def _existing_indexes(table_name: str) -> Set[str]:
    if context.is_offline_mode():
        return set()
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table_name not in inspector.get_table_names():
        return set()
    return {idx["name"] for idx in inspector.get_indexes(table_name) if idx.get("name")}


def _create_index_if_missing(
    index_name: str,
    table_name: str,
    columns: Sequence[str],
    unique: bool = False,
) -> None:
    if index_name not in _existing_indexes(table_name):
        op.create_index(index_name, table_name, list(columns), unique=unique)


def upgrade() -> None:
    tables = _existing_tables()

    if "agent_sessions" not in tables:
        op.create_table(
            "agent_sessions",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=True),
            sa.Column(
                "metadata_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )

    if "conversation_messages" not in tables:
        op.create_table(
            "conversation_messages",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("task_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["session_id"], ["agent_sessions.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_conversation_messages_session_id", "conversation_messages", ["session_id"]
    )
    _create_index_if_missing(
        "ix_conversation_messages_task_id", "conversation_messages", ["task_id"]
    )

    if "tasks" not in tables:
        op.create_table(
            "tasks",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("goal", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column(
                "plan_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True
            ),
            sa.Column("final_response", sa.Text(), nullable=True),
            sa.Column(
                "evaluation_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=True,
            ),
            sa.Column(
                "reflection_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=True,
            ),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("model_used", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(
                ["session_id"], ["agent_sessions.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_tasks_session_id", "tasks", ["session_id"])
    _create_index_if_missing("ix_tasks_status", "tasks", ["status"])

    if "execution_logs" not in tables:
        op.create_table(
            "execution_logs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("task_id", sa.String(length=36), nullable=False),
            sa.Column("step_index", sa.Integer(), nullable=False),
            sa.Column("phase", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False),
            sa.Column(
                "details_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_execution_logs_task_id", "execution_logs", ["task_id"]
    )

    if "task_feedback" not in tables:
        op.create_table(
            "task_feedback",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("task_id", sa.String(length=36), nullable=False),
            sa.Column("rating", sa.Integer(), nullable=False),
            sa.Column("is_helpful", sa.Boolean(), nullable=True),
            sa.Column("comment", sa.Text(), nullable=True),
            sa.Column("correction", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_task_feedback_task_id", "task_feedback", ["task_id"])

    if "episodic_memories" not in tables:
        op.create_table(
            "episodic_memories",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("task_id", sa.String(length=36), nullable=False),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("goal", sa.Text(), nullable=False),
            sa.Column("plan_summary", sa.Text(), nullable=False),
            sa.Column("outcome", sa.String(length=32), nullable=False),
            sa.Column("final_response_summary", sa.Text(), nullable=True),
            sa.Column(
                "evaluation_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=True,
            ),
            sa.Column(
                "reflection_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=True,
            ),
            sa.Column("feedback_summary", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(
                ["session_id"], ["agent_sessions.id"], ondelete="CASCADE"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_episodic_memories_task_id", "episodic_memories", ["task_id"], unique=True
    )
    _create_index_if_missing(
        "ix_episodic_memories_session_id", "episodic_memories", ["session_id"]
    )
    _create_index_if_missing(
        "ix_episodic_memories_outcome", "episodic_memories", ["outcome"]
    )

    if "learning_versions" not in tables:
        op.create_table(
            "learning_versions",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("artifact_type", sa.String(length=64), nullable=False),
            sa.Column("artifact_key", sa.String(length=128), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("parent_version_id", sa.String(length=36), nullable=True),
            sa.Column(
                "payload_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("confidence_score", sa.Float(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("rollback_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_learning_versions_artifact_type", "learning_versions", ["artifact_type"]
    )
    _create_index_if_missing(
        "ix_learning_versions_artifact_key", "learning_versions", ["artifact_key"]
    )
    _create_index_if_missing(
        "ix_learning_versions_is_active", "learning_versions", ["is_active"]
    )
    _create_index_if_missing(
        "ix_learning_versions_type_key_version",
        "learning_versions",
        ["artifact_type", "artifact_key", "version"],
    )


def downgrade() -> None:
    # Non-destructive policy: baseline tables and user data are never dropped.
    pass
