"""Phase 5 scheduled learning, background jobs, consolidated knowledge, and strategy snapshots.

Revision ID: 0003_phase5_scheduled_learning
Revises: 0002_phase3_learning_schema
Create Date: 2026-12-11
"""

from typing import Sequence, Set, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_phase5_scheduled_learning"
down_revision: Union[str, None] = "0002_phase3_learning_schema"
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

    if "scheduled_jobs" not in tables:
        op.create_table(
            "scheduled_jobs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("job_key", sa.String(length=128), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("interval_hours", sa.Integer(), nullable=False),
            sa.Column("batch_size", sa.Integer(), nullable=False),
            sa.Column("lookback_days", sa.Integer(), nullable=False),
            sa.Column("consolidation_enabled", sa.Boolean(), nullable=False),
            sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_successful_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_checkpoint_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("is_running", sa.Boolean(), nullable=False),
            sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_scheduled_jobs_job_key", "scheduled_jobs", ["job_key"], unique=True
    )

    if "background_jobs" not in tables:
        op.create_table(
            "background_jobs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("job_type", sa.String(length=64), nullable=False),
            sa.Column("scheduled_job_id", sa.String(length=36), nullable=True),
            sa.Column("trigger_source", sa.String(length=32), nullable=False),
            sa.Column("idempotency_key", sa.String(length=128), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("attempt_count", sa.Integer(), nullable=False),
            sa.Column("max_retries", sa.Integer(), nullable=False),
            sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("duration_seconds", sa.Float(), nullable=True),
            sa.Column("error_summary", sa.Text(), nullable=True),
            sa.Column(
                "result_summary_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(
                ["scheduled_job_id"], ["scheduled_jobs.id"], ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_background_jobs_job_type", "background_jobs", ["job_type"])
    _create_index_if_missing(
        "ix_background_jobs_scheduled_job_id", "background_jobs", ["scheduled_job_id"]
    )
    _create_index_if_missing(
        "ix_background_jobs_idempotency_key",
        "background_jobs",
        ["idempotency_key"],
        unique=True,
    )
    _create_index_if_missing("ix_background_jobs_status", "background_jobs", ["status"])

    if "consolidated_knowledge" not in tables:
        op.create_table(
            "consolidated_knowledge",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("knowledge_key", sa.String(length=128), nullable=False),
            sa.Column("knowledge_type", sa.String(length=64), nullable=False),
            sa.Column("source_type", sa.String(length=64), nullable=False),
            sa.Column("insight_text", sa.Text(), nullable=False),
            sa.Column(
                "supporting_episode_ids",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column("evidence_count", sa.Integer(), nullable=False),
            sa.Column("confidence_score", sa.Float(), nullable=False),
            sa.Column("verification_status", sa.String(length=32), nullable=False),
            sa.Column("contradiction_notes", sa.Text(), nullable=True),
            sa.Column("chroma_document_id", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_consolidated_knowledge_knowledge_key",
        "consolidated_knowledge",
        ["knowledge_key"],
        unique=True,
    )
    _create_index_if_missing(
        "ix_consolidated_knowledge_knowledge_type",
        "consolidated_knowledge",
        ["knowledge_type"],
    )
    _create_index_if_missing(
        "ix_consolidated_knowledge_verification_status",
        "consolidated_knowledge",
        ["verification_status"],
    )

    if "strategy_snapshots" not in tables:
        op.create_table(
            "strategy_snapshots",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("strategy_key", sa.String(length=128), nullable=False),
            sa.Column("active_version", sa.Integer(), nullable=True),
            sa.Column("total_uses", sa.Integer(), nullable=False),
            sa.Column("successful_uses", sa.Integer(), nullable=False),
            sa.Column("failed_uses", sa.Integer(), nullable=False),
            sa.Column("success_rate", sa.Float(), nullable=False),
            sa.Column("avg_confidence", sa.Float(), nullable=False),
            sa.Column("trend_direction", sa.String(length=32), nullable=False),
            sa.Column("degradation_detected", sa.Boolean(), nullable=False),
            sa.Column("window_days", sa.Integer(), nullable=False),
            sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_strategy_snapshots_strategy_key", "strategy_snapshots", ["strategy_key"]
    )
    _create_index_if_missing(
        "ix_strategy_snapshots_snapshot_at", "strategy_snapshots", ["snapshot_at"]
    )


def downgrade() -> None:
    # Non-destructive policy: never drop Phase 5 tables or data automatically.
    pass
