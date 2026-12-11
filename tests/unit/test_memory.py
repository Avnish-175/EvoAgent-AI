"""Unit tests for Episodic, Procedural, and Semantic memory components."""

import pytest

from app.db.models import SessionModel, TaskModel
from app.memory.base import MemoryItem, MemoryQuery
from app.memory.episodic import EpisodeRecord, PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory, ProcedureTemplate
from app.memory.semantic import SemanticMemoryStore


def _seed_session_and_task(db, session_id="sess-1", task_id="task-1", goal="Calculate 2 + 2"):
    sess = db.query(SessionModel).filter(SessionModel.id == session_id).first()
    if not sess:
        sess = SessionModel(id=session_id, title="Test Session")
        db.add(sess)
        db.flush()
    task = TaskModel(id=task_id, session_id=sess.id, goal=goal, status="completed")
    db.add(task)
    db.commit()
    return sess, task


def test_episodic_memory_crud_filter_pagination_and_upsert(db_session):
    _seed_session_and_task(db_session, "sess-1", "task-1", "Calculate compound interest")
    _seed_session_and_task(db_session, "sess-2", "task-2", "Summarize quarterly report")

    mem = PostgresEpisodicMemory(db_session)

    ep1_id = mem.record_episode(
        EpisodeRecord(
            task_id="task-1",
            session_id="sess-1",
            goal="Calculate compound interest",
            plan_summary="Use calculator",
            outcome="awaiting_approval",
        )
    )
    mem.record_episode(
        EpisodeRecord(
            task_id="task-2",
            session_id="sess-2",
            goal="Summarize quarterly report",
            plan_summary="Analyze text",
            outcome="failed",
        )
    )

    # Idempotent upsert on same task_id updates existing episode instead of duplicating
    ep1_updated_id = mem.record_episode(
        EpisodeRecord(
            task_id="task-1",
            session_id="sess-1",
            goal="Calculate compound interest",
            plan_summary="Use calculator and verify",
            outcome="completed",
            final_response_summary="Result is 110",
        )
    )
    assert ep1_updated_id == ep1_id

    fetched = mem.get_by_id(ep1_id)
    assert fetched is not None
    assert fetched.outcome == "completed"
    assert fetched.final_response_summary == "Result is 110"

    by_task = mem.get_by_task_id("task-1")
    assert by_task is not None and by_task.id == ep1_id

    # Filtering and pagination
    items, total = mem.search_episodes(outcome="completed", query_text="compound", limit=1, offset=0)
    assert total == 1
    assert len(items) == 1
    assert items[0].task_id == "task-1"

    stats = mem.get_stats()
    assert stats["total_episodes"] == 2
    assert stats["successful_episodes"] == 1
    assert stats["failed_episodes"] == 1


def test_procedural_memory_matching_approval_and_version_lifecycle(db_session):
    proc_mem = PostgresProceduralMemory(db_session)

    # Unapproved procedure must not be matched for reuse
    proc_mem.register_procedure(
        ProcedureTemplate(
            procedure_key="unapproved_math",
            description="Calculate arithmetic percentages",
            steps_template=["Compute percentage"],
            is_global=True,
            is_active=True,
            is_approved=False,
        )
    )
    assert proc_mem.find_matching_procedures("Calculate arithmetic percentages") == []

    # Approved v1 and v2
    proc_mem.register_procedure(
        ProcedureTemplate(
            procedure_key="math_check",
            description="Calculate arithmetic expression and verify result",
            steps_template=["Run calculator", "Verify units"],
            confidence_score=0.6,
            is_global=True,
            is_active=True,
            is_approved=True,
        )
    )
    proc_mem.register_procedure(
        ProcedureTemplate(
            procedure_key="math_check",
            description="Calculate arithmetic expression with double-check",
            steps_template=["Parse expression", "Run calculator", "Verify"],
            confidence_score=0.8,
            is_global=True,
            is_active=True,
            is_approved=True,
        )
    )

    versions = proc_mem.get_procedure_versions("math_check")
    assert len(versions) == 2
    active_versions = [v for v in versions if v.is_active]
    assert len(active_versions) == 1
    assert active_versions[0].version == 2

    matches = proc_mem.find_matching_procedures("Calculate arithmetic expression")
    assert len(matches) == 1
    assert matches[0].procedure_key == "math_check"
    assert matches[0].version == 2

    # Record outcome updates stats
    proc_mem.record_procedure_outcome("math_check", succeeded=True)
    updated_v2 = proc_mem.get_procedure_versions("math_check")[0]
    assert updated_v2.usage_count == 1
    assert updated_v2.success_count == 1
    assert updated_v2.success_rate == 1.0

    # Deactivate and reactivate
    deactivated = proc_mem.set_procedure_active("math_check", is_active=False, version=2)
    assert deactivated is not None and not deactivated.is_active
    assert proc_mem.find_matching_procedures("Calculate arithmetic expression") == []

    proc_mem.set_procedure_active("math_check", is_active=True, version=2)

    # Rollback to v1
    rolled = proc_mem.rollback_procedure("math_check", reason="v2 regression")
    assert rolled is not None
    assert rolled.version == 1
    assert rolled.is_active is True

    all_versions = proc_mem.get_procedure_versions("math_check")
    assert sum(1 for v in all_versions if v.is_active) == 1


def test_semantic_memory_graceful_chromadb_failure(monkeypatch):
    store = SemanticMemoryStore(persist_directory="./nonexistent_dir", collection_name="test")

    # Simulate ChromaDB PersistentClient raising an exception
    monkeypatch.setattr(store, "_ensure_collection", lambda: None)

    assert store.health_check() is False
    assert store.retrieve(MemoryQuery(query_text="hello")) == []
    assert store.clear() == 0
    with pytest.raises(RuntimeError):
        store.store(MemoryItem(memory_type="semantic", content="fact"))
