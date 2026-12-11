"""Unit tests for Phase 5: Scheduler, BackgroundJobManager, Consolidator, and Strategy/Feedback trends."""

from datetime import datetime, timedelta, timezone

import pytest

from app.core.config import Settings
from app.db.models import (
    BackgroundJobModel,
    ConsolidatedKnowledgeModel,
    EpisodicMemoryModel,
    FeedbackModel,
    ScheduledJobModel,
    SessionModel,
    TaskModel,
)
from app.learning.consolidator import ExperienceConsolidator
from app.learning.feedback_processor import PostgresFeedbackProcessor
from app.learning.job_manager import BackgroundJobManager, JobStateError
from app.learning.scheduler import ScheduledLearningService
from app.learning.strategy_optimizer import PostgresStrategyOptimizer
from tests.conftest import MockSemanticMemory


def _seed_episode(db, task_id, goal, outcome="completed", task_succeeded=True, session_id="sess-p5"):
    sess = db.query(SessionModel).filter(SessionModel.id == session_id).first()
    if not sess:
        sess = SessionModel(id=session_id)
        db.add(sess)
        db.flush()

    t = TaskModel(
        id=task_id,
        session_id=session_id,
        goal=goal,
        status=outcome,
        plan_json=[{"step_id": 1, "description": "Use calculator", "action_type": "tool"}],
        evaluation_json={"task_succeeded": task_succeeded, "confidence": 0.85},
    )
    db.add(t)
    db.flush()
    ep = EpisodicMemoryModel(
        task_id=task_id,
        session_id=session_id,
        goal=goal,
        plan_summary="Use calculator",
        outcome=outcome,
        evaluation_json={"task_succeeded": task_succeeded, "confidence": 0.85},
    )
    db.add(ep)
    db.commit()
    return ep


def test_scheduler_config_enable_disable_and_overlap_prevention(db_session):
    settings = Settings(learning_scheduler_enabled=False, learning_schedule_interval_hours=6)
    svc = ScheduledLearningService(db=db_session, settings=settings)

    sched = svc.get_or_create_schedule()
    assert sched.enabled is False

    # Scheduled trigger skipped when disabled
    skipped = svc.run_scheduled_cycle(trigger_source="scheduler", force=False)
    assert skipped["skipped"] is True

    # Enable scheduler
    updated = svc.update_config(enabled=True, interval_hours=4, batch_size=10)
    assert updated.enabled is True
    assert updated.interval_hours == 4
    assert updated.next_run_at is not None

    # Simulate active lock -> overlapping run must be skipped
    updated.is_running = True
    db_session.commit()
    overlap = svc.run_scheduled_cycle(trigger_source="manual", force=True)
    assert overlap["skipped"] is True
    assert "already running" in overlap["reason"]


def test_scheduled_run_idempotency(db_session):
    settings = Settings(learning_scheduler_enabled=True)
    svc = ScheduledLearningService(
        db=db_session, settings=settings, semantic_memory=MockSemanticMemory(available=True)
    )
    first = svc.run_scheduled_cycle(trigger_source="scheduler")
    assert first["skipped"] is False

    # Same hour scheduled window must be idempotent
    second = svc.run_scheduled_cycle(trigger_source="scheduler")
    assert second["skipped"] is True
    assert second["job_id"] == first["job_id"]


def test_background_job_transitions_retries_and_restart_recovery(db_session):
    mgr = BackgroundJobManager(db_session, max_retries=2, backoff_seconds=30)
    job, created = mgr.create_job(job_type="scheduled_learning", trigger_source="manual")
    assert created is True
    assert job.status == "pending"

    mgr.mark_running(job.id)
    mgr.mark_failed(job.id, "Transient Ollama timeout")
    failed = mgr.get_job(job.id)
    assert failed.status == "failed"
    assert failed.attempt_count == 1
    assert failed.next_retry_at is not None

    # Retry 2
    mgr.prepare_retry(job.id)
    mgr.mark_running(job.id)
    mgr.mark_failed(job.id, "Second failure")

    # Max retries reached -> further retry must raise JobStateError (no infinite retry loop)
    with pytest.raises(JobStateError):
        mgr.prepare_retry(job.id)

    # Restart recovery clears stale running job and scheduler lock
    stale_job, _ = mgr.create_job(job_type="scheduled_learning")
    mgr.mark_running(stale_job.id)
    sched = ScheduledJobModel(job_key="scheduled_learning_cycle", is_running=True)
    db_session.add(sched)
    db_session.commit()

    recovered = mgr.recover_interrupted_jobs()
    assert recovered == 1
    assert mgr.get_job(stale_job.id).status == "failed"
    db_session.refresh(sched)
    assert sched.is_running is False


def test_experience_consolidation_provenance_contradiction_and_chroma_failure(db_session):
    _seed_episode(db_session, "c1", "Calculate quarterly tax", outcome="completed", task_succeeded=True)
    _seed_episode(db_session, "c2", "Calculate quarterly tax", outcome="completed", task_succeeded=True)
    # Contradictory failure on same topic
    _seed_episode(db_session, "c3", "Calculate quarterly tax", outcome="failed", task_succeeded=False)

    # Offline ChromaDB must not crash consolidation
    offline_sem = MockSemanticMemory(available=False)
    consolidator = ExperienceConsolidator(db=db_session, semantic_memory=offline_sem, min_evidence=2)
    summary = consolidator.consolidate_recent(lookback_days=7, batch_size=20)

    assert summary["episodes_scanned"] == 3
    assert summary["insights_created"] == 1
    assert summary["contradictions_detected"] >= 1

    insights = db_session.query(ConsolidatedKnowledgeModel).all()
    assert len(insights) == 1
    assert insights[0].verification_status == "contradictory"
    assert insights[0].source_type == "consolidated_experience"
    assert len(insights[0].supporting_episode_ids) == 2

    # Re-running does not create duplicate insight
    summary2 = consolidator.consolidate_recent(lookback_days=7, batch_size=20)
    assert summary2["insights_created"] == 0


def test_strategy_trends_and_repeated_feedback_corrections(db_session):
    _seed_episode(db_session, "st1", "Goal A", outcome="failed", task_succeeded=False)
    _seed_episode(db_session, "st2", "Goal B", outcome="failed", task_succeeded=False)
    _seed_episode(db_session, "st3", "Goal C", outcome="failed", task_succeeded=False)

    db_session.add(FeedbackModel(task_id="st1", rating=2, correction="Verify units"))
    db_session.add(FeedbackModel(task_id="st2", rating=1, correction="Verify units"))
    db_session.commit()

    opt = PostgresStrategyOptimizer(db_session, min_evidence=3)
    snaps = opt.analyze_strategy_trends(window_days=7, limit=20)
    assert len(snaps) == 1
    assert snaps[0].degradation_detected is True
    assert snaps[0].trend_direction == "degrading"

    fb_proc = PostgresFeedbackProcessor(db_session)
    repeated = fb_proc.detect_repeated_corrections()
    assert len(repeated) == 1
    assert repeated[0]["count"] == 2
