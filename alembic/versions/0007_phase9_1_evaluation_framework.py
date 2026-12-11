"""Phase 9.1: Evaluation framework datasets, cases, runs, and results tables.

Revision ID: 0007_phase9_1_evaluation_framework
Revises: 0006_phase8_2_research_workflows
Create Date: 2026-12-12
"""

from typing import Sequence, Set, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0007_phase9_1_evaluation_framework"
down_revision: Union[str, None] = "0006_phase8_2_research_workflows"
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

    if "evaluation_datasets" not in tables:
        op.create_table(
            "evaluation_datasets",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_global", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_evaluation_datasets_user_id", "evaluation_datasets", ["user_id"])
    _create_index_if_missing("ix_evaluation_datasets_is_active", "evaluation_datasets", ["is_active"])
    _create_index_if_missing("ix_evaluation_datasets_is_global", "evaluation_datasets", ["is_global"])

    if "evaluation_cases" not in tables:
        op.create_table(
            "evaluation_cases",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("dataset_id", sa.String(length=36), nullable=False),
            sa.Column("case_key", sa.String(length=128), nullable=False),
            sa.Column("category", sa.String(length=64), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("input_scenario_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("expected_behavior_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("evaluation_criteria_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("expected_outcome", sa.String(length=64), nullable=False),
            sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["dataset_id"], ["evaluation_datasets.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_evaluation_cases_dataset_id", "evaluation_cases", ["dataset_id"])
    _create_index_if_missing("ix_evaluation_cases_case_key", "evaluation_cases", ["case_key"])
    _create_index_if_missing("ix_evaluation_cases_category", "evaluation_cases", ["category"])
    _create_index_if_missing("ix_evaluation_cases_enabled", "evaluation_cases", ["enabled"])

    if "evaluation_runs" not in tables:
        op.create_table(
            "evaluation_runs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("dataset_id", sa.String(length=36), nullable=False),
            sa.Column("dataset_version", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("overall_score", sa.Float(), nullable=True),
            sa.Column("category_scores_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("total_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("passed_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("skipped_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["dataset_id"], ["evaluation_datasets.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_evaluation_runs_dataset_id", "evaluation_runs", ["dataset_id"])
    _create_index_if_missing("ix_evaluation_runs_user_id", "evaluation_runs", ["user_id"])
    _create_index_if_missing("ix_evaluation_runs_status", "evaluation_runs", ["status"])

    if "evaluation_results" not in tables:
        op.create_table(
            "evaluation_results",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("run_id", sa.String(length=36), nullable=False),
            sa.Column("case_id", sa.String(length=36), nullable=False),
            sa.Column("case_key", sa.String(length=128), nullable=False),
            sa.Column("category", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("score", sa.Float(), nullable=True),
            sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
            sa.Column("criterion_scores_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("actual_output_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
            sa.Column("failure_explanation", sa.Text(), nullable=True),
            sa.Column("duration_ms", sa.Float(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["case_id"], ["evaluation_cases.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["run_id"], ["evaluation_runs.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    _create_index_if_missing("ix_evaluation_results_run_id", "evaluation_results", ["run_id"])
    _create_index_if_missing("ix_evaluation_results_case_id", "evaluation_results", ["case_id"])
    _create_index_if_missing("ix_evaluation_results_category", "evaluation_results", ["category"])
    _create_index_if_missing("ix_evaluation_results_status", "evaluation_results", ["status"])


def downgrade() -> None:
    """Non-destructive downgrade: evaluation tables and data are preserved."""
    pass
