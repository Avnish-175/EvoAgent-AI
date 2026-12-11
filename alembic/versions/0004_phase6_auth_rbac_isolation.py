"""Phase 6.1: Multi-user authentication, RBAC, and user ownership columns.

Revision ID: 0004_phase6_auth_rbac_isolation
Revises: 0003_phase5_scheduled_learning
Create Date: 2026-12-11
"""

from typing import Sequence, Set, Union

from alembic import context, op
import sqlalchemy as sa

revision: str = "0004_phase6_auth_rbac_isolation"
down_revision: Union[str, None] = "0003_phase5_scheduled_learning"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _existing_tables() -> Set[str]:
    if context.is_offline_mode():
        return set()
    return set(sa.inspect(op.get_bind()).get_table_names())


def _existing_columns(table_name: str) -> Set[str]:
    if context.is_offline_mode():
        return set()
    inspector = sa.inspect(op.get_bind())
    if table_name not in inspector.get_table_names():
        return set()
    return {col["name"] for col in inspector.get_columns(table_name)}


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


def _add_user_id_column(table_name: str, ondelete: str = "CASCADE") -> None:
    if context.is_offline_mode() or table_name in _existing_tables():
        cols = _existing_columns(table_name)
        if "user_id" not in cols:
            op.add_column(
                table_name,
                sa.Column("user_id", sa.String(length=36), nullable=True),
            )
            op.create_foreign_key(
                f"fk_{table_name}_user_id_users",
                table_name,
                "users",
                ["user_id"],
                ["id"],
                ondelete=ondelete,
            )
        _create_index_if_missing(f"ix_{table_name}_user_id", table_name, ["user_id"])


def upgrade() -> None:
    tables = _existing_tables()

    if "users" not in tables:
        op.create_table(
            "users",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("username", sa.String(length=64), nullable=False),
            sa.Column("password_hash", sa.String(length=255), nullable=False),
            sa.Column("role", sa.String(length=32), nullable=False, server_default=sa.text("'user'")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("failed_login_attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_users_email", "users", ["email"], unique=True)
    _create_index_if_missing("ix_users_username", "users", ["username"], unique=True)
    _create_index_if_missing("ix_users_role", "users", ["role"])
    _create_index_if_missing("ix_users_is_active", "users", ["is_active"])

    if "revoked_tokens" not in tables:
        op.create_table(
            "revoked_tokens",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("jti", sa.String(length=64), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_revoked_tokens_jti", "revoked_tokens", ["jti"], unique=True)
    _create_index_if_missing("ix_revoked_tokens_user_id", "revoked_tokens", ["user_id"])

    # Nullable user_id columns preserve legacy single-user rows safely without fabricating an owner
    for tbl in (
        "agent_sessions",
        "conversation_messages",
        "tasks",
        "execution_logs",
        "task_feedback",
        "episodic_memories",
    ):
        _add_user_id_column(tbl, ondelete="CASCADE")

    for tbl in (
        "learning_versions",
        "learning_proposals",
        "learning_runs",
        "scheduled_jobs",
        "background_jobs",
        "consolidated_knowledge",
        "strategy_snapshots",
    ):
        _add_user_id_column(tbl, ondelete="SET NULL")

    # Add is_global flags for shared vs. private procedural and consolidated knowledge
    for tbl in ("learning_versions", "consolidated_knowledge"):
        if context.is_offline_mode() or tbl in _existing_tables():
            cols = _existing_columns(tbl)
            if "is_global" not in cols:
                op.add_column(
                    tbl,
                    sa.Column(
                        "is_global",
                        sa.Boolean(),
                        nullable=False,
                        server_default=sa.text("false"),
                    ),
                )
            _create_index_if_missing(f"ix_{tbl}_is_global", tbl, ["is_global"])


def downgrade() -> None:
    # Non-destructive policy: never drop user accounts, ownership columns, or records.
    pass
