"""Phase 3 learning schema: extend learning_versions and add learning_proposals & learning_runs.

Revision ID: 0002_phase3_learning_schema
Revises: 0001_baseline_schema
Create Date: 2026-12-11
"""

from typing import Sequence, Set, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_phase3_learning_schema"
down_revision: Union[str, None] = "0001_baseline_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> Set[str]:
    if context.is_offline_mode():
        return set()
    bind = op.get_bind()
    return set(sa.inspect(bind).get_table_names())


def _existing_columns(table_name: str) -> Set[str]:
    if context.is_offline_mode():
        return set()
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if table_name not in inspector.get_table_names():
        return set()
    return {col["name"] for col in inspector.get_columns(table_name)}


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

    # 1. Safely extend learning_versions with Phase 3 columns if missing
    if context.is_offline_mode() or "learning_versions" in tables:
        cols = _existing_columns("learning_versions")
        if "proposal_id" not in cols:
            op.add_column(
                "learning_versions",
                sa.Column("proposal_id", sa.String(length=36), nullable=True),
            )
        if "status" not in cols:
            op.add_column(
                "learning_versions",
                sa.Column(
                    "status",
                    sa.String(length=32),
                    nullable=False,
                    server_default=sa.text("'active'"),
                ),
            )
        if "approved_by" not in cols:
            op.add_column(
                "learning_versions",
                sa.Column("approved_by", sa.String(length=128), nullable=True),
            )
        if "approved_at" not in cols:
            op.add_column(
                "learning_versions",
                sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            )
        if "activated_at" not in cols:
            op.add_column(
                "learning_versions",
                sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
            )
        if "updated_at" not in cols:
            op.add_column(
                "learning_versions",
                sa.Column(
                    "updated_at",
                    sa.DateTime(timezone=True),
                    nullable=False,
                    server_default=sa.text("CURRENT_TIMESTAMP"),
                ),
            )

        _create_index_if_missing(
            "ix_learning_versions_proposal_id", "learning_versions", ["proposal_id"]
        )
        _create_index_if_missing(
            "ix_learning_versions_status", "learning_versions", ["status"]
        )
        if not context.is_offline_mode():
            _create_index_if_missing(
                "ix_learning_versions_type_key_version",
                "learning_versions",
                ["artifact_type", "artifact_key", "version"],
            )

    # 2. Create learning_proposals if missing
    if "learning_proposals" not in tables:
        op.create_table(
            "learning_proposals",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("artifact_type", sa.String(length=64), nullable=False),
            sa.Column("artifact_key", sa.String(length=128), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("proposed_version", sa.Integer(), nullable=False),
            sa.Column("parent_version_id", sa.String(length=36), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("confidence_score", sa.Float(), nullable=False),
            sa.Column("evidence_count", sa.Integer(), nullable=False),
            sa.Column(
                "supporting_episode_ids",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "evidence_summary_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column(
                "payload_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("source_task_id", sa.String(length=36), nullable=True),
            sa.Column("source_feedback_id", sa.String(length=36), nullable=True),
            sa.Column("reviewed_by", sa.String(length=128), nullable=True),
            sa.Column("review_notes", sa.Text(), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("rollback_reason", sa.Text(), nullable=True),
            sa.Column("learning_version_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_learning_proposals_artifact_type", "learning_proposals", ["artifact_type"]
    )
    _create_index_if_missing(
        "ix_learning_proposals_artifact_key", "learning_proposals", ["artifact_key"]
    )
    _create_index_if_missing(
        "ix_learning_proposals_status", "learning_proposals", ["status"]
    )
    _create_index_if_missing(
        "ix_learning_proposals_source_task_id", "learning_proposals", ["source_task_id"]
    )
    _create_index_if_missing(
        "ix_learning_proposals_source_feedback_id",
        "learning_proposals",
        ["source_feedback_id"],
    )

    # 3. Create learning_runs idempotency ledger if missing
    if "learning_runs" not in tables:
        op.create_table(
            "learning_runs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("idempotency_key", sa.String(length=128), nullable=False),
            sa.Column("task_id", sa.String(length=36), nullable=False),
            sa.Column("feedback_id", sa.String(length=36), nullable=True),
            sa.Column("outcome_summary", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing(
        "ix_learning_runs_idempotency_key",
        "learning_runs",
        ["idempotency_key"],
        unique=True,
    )
    _create_index_if_missing("ix_learning_runs_task_id", "learning_runs", ["task_id"])
    _create_index_if_missing(
        "ix_learning_runs_feedback_id", "learning_runs", ["feedback_id"]
    )


def downgrade() -> None:
    # Non-destructive policy: never drop Phase 3 columns or tables automatically.
    pass
