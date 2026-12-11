"""Validation tests for Alembic configuration, offline SQL generation, and migration paths."""

import os

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest


def test_alembic_revision_graph_order():
    cfg = Config("alembic.ini")
    script = ScriptDirectory.from_config(cfg)

    heads = script.get_heads()
    assert heads == ["0007_phase9_1_evaluation_framework"]

    revisions = [rev.revision for rev in script.walk_revisions()]
    assert revisions == [
        "0007_phase9_1_evaluation_framework",
        "0006_phase8_2_research_workflows",
        "0005_phase6_approvals_audit",
        "0004_phase6_auth_rbac_isolation",
        "0003_phase5_scheduled_learning",
        "0002_phase3_learning_schema",
        "0001_baseline_schema",
    ]


def test_alembic_offline_sql_generation(capsys):
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head", sql=True)
    sql_text = capsys.readouterr().out

    expected_tables = [
        "agent_sessions",
        "conversation_messages",
        "tasks",
        "execution_logs",
        "task_feedback",
        "episodic_memories",
        "learning_versions",
        "learning_proposals",
        "learning_runs",
        "scheduled_jobs",
        "background_jobs",
        "consolidated_knowledge",
        "strategy_snapshots",
        "users",
        "revoked_tokens",
        "tool_approvals",
        "audit_logs",
        "research_records",
        "workflows",
        "workflow_versions",
        "workflow_executions",
        "evaluation_datasets",
        "evaluation_cases",
        "evaluation_runs",
        "evaluation_results",
    ]
    for tbl in expected_tables:
        assert f"CREATE TABLE {tbl}" in sql_text

    assert "ALTER TABLE learning_versions ADD COLUMN proposal_id" in sql_text
    assert "ALTER TABLE learning_versions ADD COLUMN status" in sql_text
    assert "CREATE UNIQUE INDEX ix_episodic_memories_task_id" in sql_text
    assert "CREATE UNIQUE INDEX ix_learning_runs_idempotency_key" in sql_text
    assert "JSONB" in sql_text


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="Online PostgreSQL migration test requires isolated TEST_DATABASE_URL.",
)
def test_alembic_online_upgrade_and_adoption_on_disposable_postgres(monkeypatch):
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in url.lower():
        pytest.fail("TEST_DATABASE_URL must point to a dedicated test database.")

    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    # Re-running upgrade head must be idempotent
    command.upgrade(cfg, "head")
