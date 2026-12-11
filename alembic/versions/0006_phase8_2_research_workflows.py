"""Phase 8.2: Research records and versioned reusable workflow tables.

Revision ID: 0006_phase8_2_research_workflows
Revises: 0005_phase6_approvals_audit
Create Date: 2026-12-11
"""

from typing import Sequence, Set, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_phase8_2_research_workflows"
down_revision: Union[str, None] = "0005_phase6_approvals_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> Set[str]:
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def _existing_indexes(table_name: str) -> Set[str]:
    if context.is_offline_mode():
        return set()
    inspector = sa.inspect(op.get_bind())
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

    if "research_records" not in tables:
        op.create_table(
            "research_records",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("query", sa.Text(), nullable=False),
            sa.Column("provider", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column(
                "sources_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column("summary", sa.Text(), nullable=True),
            sa.Column(
                "conflicts_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_research_records_user_id", "research_records", ["user_id"])
    _create_index_if_missing("ix_research_records_status", "research_records", ["status"])

    if "workflows" not in tables:
        op.create_table(
            "workflows",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("current_version", sa.Integer(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("is_learned", sa.Boolean(), nullable=False),
            sa.Column("is_approved", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_workflows_user_id", "workflows", ["user_id"])
    _create_index_if_missing("ix_workflows_name", "workflows", ["name"])
    _create_index_if_missing("ix_workflows_is_active", "workflows", ["is_active"])

    if "workflow_versions" not in tables:
        op.create_table(
            "workflow_versions",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("workflow_id", sa.String(length=36), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("parent_version_id", sa.String(length=36), nullable=True),
            sa.Column(
                "definition_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("rollback_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["workflow_id"], ["workflows.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_workflow_versions_workflow_id", "workflow_versions", ["workflow_id"])
    _create_index_if_missing("ix_workflow_versions_is_active", "workflow_versions", ["is_active"])

    if "workflow_executions" not in tables:
        op.create_table(
            "workflow_executions",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("workflow_id", sa.String(length=36), nullable=False),
            sa.Column("workflow_version", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column(
                "inputs_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column(
                "step_results_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'[]'::jsonb"),
            ),
            sa.Column(
                "outputs_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("duration_seconds", sa.Float(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["workflow_id"], ["workflows.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_workflow_executions_workflow_id", "workflow_executions", ["workflow_id"])
    _create_index_if_missing("ix_workflow_executions_user_id", "workflow_executions", ["user_id"])
    _create_index_if_missing("ix_workflow_executions_status", "workflow_executions", ["status"])


def downgrade() -> None:
    # Non-destructive policy: preserve research and workflow history.
    pass
