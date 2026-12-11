"""Unit tests for FeedbackProcessor, ExperienceEvaluator, SkillLearner, and StrategyOptimizer."""

from app.db.models import (
    EpisodicMemoryModel,
    FeedbackModel,
    LearningProposalModel,
    SessionModel,
    TaskModel,
)
from app.learning.experience_evaluator import PostgresExperienceEvaluator
from app.learning.feedback_processor import PostgresFeedbackProcessor
from app.learning.skill_learner import PostgresSkillLearner
from app.learning.strategy_optimizer import PostgresStrategyOptimizer


def _create_task_with_episode(
    db,
    task_id: str,
    goal: str,
    status: str = "completed",
    task_succeeded: bool = True,
    confidence: float = 0.85,
    plan_json=None,
    session_id: str = "sess-learn",
):
    sess = db.query(SessionModel).filter(SessionModel.id == session_id).first()
    if not sess:
        sess = SessionModel(id=session_id)
        db.add(sess)
        db.flush()

    plan = plan_json or [
        {"step_id": 1, "description": "Use calculator", "action_type": "tool", "tool_name": "calculator"}
    ]
    task = TaskModel(
        id=task_id,
        session_id=session_id,
        goal=goal,
        status=status,
        plan_json=plan,
        evaluation_json={"task_succeeded": task_succeeded, "confidence": confidence},
        reflection_json={"what_worked": ["Clear plan"], "improvement_notes": []},
    )
    db.add(task)
    db.flush()

    ep = EpisodicMemoryModel(
        task_id=task.id,
        session_id=session_id,
        goal=goal,
        plan_summary="Use calculator",
        outcome=status,
        evaluation_json=task.evaluation_json,
        reflection_json=task.reflection_json,
    )
    db.add(ep)
    db.commit()
    return task, ep


def test_feedback_processor_normalization_and_single_rating_guard(db_session):
    _create_task_with_episode(db_session, "t1", "Compute tax")
    db_session.add(FeedbackModel(task_id="t1", rating=5, is_helpful=True))
    db_session.commit()

    proc = PostgresFeedbackProcessor(db_session)
    sig1 = proc.process_feedback("t1", rating=5, is_helpful=True, comment="Great", correction=None)
    assert sig1.polarity == "positive"
    assert sig1.sentiment_score == 1.0
    # Single rating must NOT be sufficient for a general rule
    assert sig1.is_sufficient_for_rule is False

    # Second consistent positive rating unlocks rule sufficiency
    _create_task_with_episode(db_session, "t2", "Compute discount")
    db_session.add(FeedbackModel(task_id="t2", rating=4, is_helpful=True))
    db_session.commit()

    sig2 = proc.process_feedback("t2", rating=4, is_helpful=True, comment=None, correction=None)
    assert sig2.is_sufficient_for_rule is True

    # Negative feedback with correction
    sig_neg = proc.process_feedback(
        "t2", rating=1, is_helpful=False, comment="Wrong", correction="Round to 2 decimals"
    )
    assert sig_neg.polarity == "negative"
    assert sig_neg.sentiment_score == -1.0
    assert sig_neg.actionable_correction == "Round to 2 decimals"

    # Ambiguous rating
    sig_amb = proc.process_feedback("t2", rating=3, is_helpful=None, comment=None, correction=None)
    assert sig_amb.polarity == "ambiguous"


def test_experience_evaluator_validation_thresholds(db_session):
    _create_task_with_episode(
        db_session, "t-good", "Calculate mortgage", status="completed", task_succeeded=True, confidence=0.85
    )
    _create_task_with_episode(
        db_session, "t-neg-fb", "Calculate tax", status="completed", task_succeeded=True, confidence=0.9
    )
    db_session.add(FeedbackModel(task_id="t-neg-fb", rating=1, is_helpful=False))
    _create_task_with_episode(
        db_session, "t-low-conf", "Estimate cost", status="completed", task_succeeded=True, confidence=0.4
    )
    _create_task_with_episode(
        db_session, "t-fail", "Broken task", status="failed", task_succeeded=False, confidence=0.2
    )
    db_session.commit()

    evaluator = PostgresExperienceEvaluator(db_session)

    good = evaluator.evaluate_experience("t-good")
    assert good.is_validated_for_learning is True
    assert good.evidence_strength == "moderate"

    neg_fb = evaluator.evaluate_experience("t-neg-fb")
    assert neg_fb.is_validated_for_learning is False

    low_conf = evaluator.evaluate_experience("t-low-conf")
    assert low_conf.is_validated_for_learning is False

    failed = evaluator.evaluate_experience("t-fail")
    assert failed.is_validated_for_learning is False


def test_skill_learner_evidence_and_duplicate_prevention(db_session):
    learner = PostgresSkillLearner(db_session, min_evidence=2)

    # 1 episode is insufficient
    _create_task_with_episode(db_session, "t-s1", "Calculate monthly budget totals")
    assert learner.discover_and_propose_skills(source_task_id="t-s1") == []

    # 2nd matching validated episode triggers 1 pending declarative proposal
    _create_task_with_episode(db_session, "t-s2", "Calculate monthly budget totals")
    proposals = learner.discover_and_propose_skills(source_task_id="t-s2")
    assert len(proposals) == 1
    prop = proposals[0]
    assert prop.status == "pending"
    assert prop.artifact_type == "skill"
    assert prop.evidence_count == 2
    assert len(prop.supporting_episode_ids) == 2
    assert isinstance(prop.payload_json.get("steps_template"), list)

    # Re-running does not create duplicate proposals
    assert learner.discover_and_propose_skills(source_task_id="t-s2") == []


def test_strategy_optimizer_metrics_and_insufficient_evidence(db_session):
    opt = PostgresStrategyOptimizer(db_session, min_evidence=3)

    # Only 2 tasks -> insufficient evidence for proposals
    _create_task_with_episode(
        db_session, "st-1", "Goal 1", status="failed", task_succeeded=False, confidence=0.2
    )
    _create_task_with_episode(
        db_session, "st-2", "Goal 2", status="failed", task_succeeded=False, confidence=0.2
    )
    assert opt.propose_strategy_recommendations(source_task_id="st-2") == []

    # 3rd failed task triggers pending recommendation
    _create_task_with_episode(
        db_session, "st-3", "Goal 3", status="failed", task_succeeded=False, confidence=0.2
    )
    metrics = opt.compute_strategy_metrics()
    assert len(metrics) == 1
    assert metrics[0].strategy_key == "tool_assisted_planning"
    assert metrics[0].total_uses == 3
    assert metrics[0].failed_uses == 3
    assert metrics[0].success_rate == 0.0

    recs = opt.propose_strategy_recommendations(source_task_id="st-3")
    assert len(recs) == 1
    assert recs[0].status == "pending"
    assert recs[0].artifact_type == "strategy"

    # Re-running does not duplicate pending recommendation
    assert opt.propose_strategy_recommendations(source_task_id="st-3") == []
