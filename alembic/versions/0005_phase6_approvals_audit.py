"""Phase 6.2: Human-in-the-loop tool approvals and immutable audit logs.

Revision ID: 0005_phase6_approvals_audit
Revises: 0004_phase6_auth_rbac_isolation
Create Date: 2026-12-11
"""

from typing import Sequence, Set, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0005_phase6_approvals_audit"
down_revision: Union[str, None] = "0004_phase6_auth_rbac_isolation"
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

    if "tool_approvals" not in tables:
        op.create_table(
            "tool_approvals",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("task_id", sa.String(length=36), nullable=True),
            sa.Column("session_id", sa.String(length=36), nullable=True),
            sa.Column("step_id", sa.Integer(), nullable=True),
            sa.Column("tool_name", sa.String(length=128), nullable=False),
            sa.Column("permission_category", sa.String(length=32), nullable=False),
            sa.Column("action_description", sa.Text(), nullable=False),
            sa.Column(
                "arguments_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("argument_hash", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("idempotency_key", sa.String(length=128), nullable=True),
            sa.Column("idempotent", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reviewer_id", sa.String(length=36), nullable=True),
            sa.Column("review_notes", sa.Text(), nullable=True),
            sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("execution_result_summary", sa.Text(), nullable=True),
            sa.Column("failure_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["session_id"], ["agent_sessions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_tool_approvals_user_id", "tool_approvals", ["user_id"])
    _create_index_if_missing("ix_tool_approvals_task_id", "tool_approvals", ["task_id"])
    _create_index_if_missing("ix_tool_approvals_session_id", "tool_approvals", ["session_id"])
    _create_index_if_missing("ix_tool_approvals_tool_name", "tool_approvals", ["tool_name"])
    _create_index_if_missing("ix_tool_approvals_argument_hash", "tool_approvals", ["argument_hash"])
    _create_index_if_missing("ix_tool_approvals_status", "tool_approvals", ["status"])
    _create_index_if_missing(
        "ix_tool_approvals_idempotency_key", "tool_approvals", ["idempotency_key"], unique=True
    )

    if "audit_logs" not in tables:
        op.create_table(
            "audit_logs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("actor_user_id", sa.String(length=36), nullable=True),
            sa.Column("event_type", sa.String(length=64), nullable=False),
            sa.Column("resource_type", sa.String(length=64), nullable=False),
            sa.Column("resource_id", sa.String(length=64), nullable=True),
            sa.Column("action", sa.String(length=64), nullable=False),
            sa.Column("outcome", sa.String(length=32), nullable=False),
            sa.Column("correlation_id", sa.String(length=64), nullable=True),
            sa.Column(
                "metadata_json",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_audit_logs_actor_user_id", "audit_logs", ["actor_user_id"])
    _create_index_if_missing("ix_audit_logs_event_type", "audit_logs", ["event_type"])
    _create_index_if_missing("ix_audit_logs_resource_type", "audit_logs", ["resource_type"])
    _create_index_if_missing("ix_audit_logs_resource_id", "audit_logs", ["resource_id"])
    _create_index_if_missing("ix_audit_logs_outcome", "audit_logs", ["outcome"])
    _create_index_if_missing("ix_audit_logs_correlation_id", "audit_logs", ["correlation_id"])
    _create_index_if_missing("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    # Non-destructive policy: preserve approval and audit history.
    pass
