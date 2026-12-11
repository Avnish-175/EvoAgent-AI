"""Essential unit checks for Phase 10 Adaptive Intelligence, Procedures, Failure Learning, and Isolation."""

from app.agent.planner import TaskPlanner
from app.db.models import UserModel
from app.evaluation.engine import _DeterministicEvalLLM
from app.learning.failure_learner import FailureLearner
from app.memory.procedural import PostgresProceduralMemory, ProcedureTemplate
from app.tools.calculator import CalculatorTool


def _create_user(db_session, email: str, username: str) -> UserModel:
    user = UserModel(
        email=email,
        username=username,
        password_hash="hashed",
        role="operator",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def test_procedure_outcome_tracking_and_unreliable_filtering(db_session):
    user = _create_user(db_session, "p10_proc@example.com", "p10_proc")
    proc_mem = PostgresProceduralMemory(db_session)

    proc_mem.register_procedure(
        ProcedureTemplate(
            user_id=user.id,
            is_global=False,
            procedure_key="analyze_quarterly_csv",
            description="Analyze quarterly revenue CSV data",
            steps_template=["Inspect CSV", "Summarize totals"],
            required_tools=["calculator"],
            is_approved=True,
            is_active=True,
            confidence_score=0.7,
        )
    )

    matches = proc_mem.find_matching_procedures(
        goal="analyze quarterly csv",
        user_id=user.id,
        available_tools={"calculator"},
    )
    assert len(matches) == 1

    # Record repeated failures -> should reduce confidence and mark unreliable
    proc_mem.record_procedure_outcome("analyze_quarterly_csv", succeeded=False, user_id=user.id)
    updated = proc_mem.record_procedure_outcome("analyze_quarterly_csv", succeeded=False, user_id=user.id)
    assert updated is not None
    assert updated.failure_count == 2
    assert updated.is_unreliable is True
    assert updated.confidence_score < 0.7

    # Unreliable procedure should be excluded by default
    filtered = proc_mem.find_matching_procedures(
        goal="analyze quarterly csv",
        user_id=user.id,
        available_tools={"calculator"},
        exclude_unreliable=True,
    )
    assert len(filtered) == 0


def test_failure_learning_categorization_and_user_isolation(db_session):
    user_a = _create_user(db_session, "p10_fa@example.com", "p10_fa")
    user_b = _create_user(db_session, "p10_fb@example.com", "p10_fb")
    fl = FailureLearner(db_session)

    rec1 = fl.analyze_and_record_failure(
        user_id=user_a.id,
        task_id="t1",
        goal="fetch external webhook report",
        error_message="Action rejected by approval policy",
    )
    assert rec1["failure_category"] == "approval_rejection"
    assert rec1["recovery_action"] == "request_approval"

    # User B cannot retrieve User A's failure patterns
    assert fl.retrieve_relevant_failures("fetch external webhook report", user_id=user_b.id) == []
    assert len(fl.retrieve_relevant_failures("fetch external webhook report", user_id=user_a.id)) == 1


def test_adaptive_planner_rationale_and_fast_path():
    planner = TaskPlanner(llm=_DeterministicEvalLLM(), max_steps=4)
    calc_schema = CalculatorTool().to_schema()

    fast_steps = planner.create_plan(
        goal="15 * 4",
        available_tools=[calc_schema],
        conversation_context=[],
    )
    assert len(fast_steps) == 1
    assert planner.last_planning_rationale["fast_path_used"] is True
    assert planner.last_planning_rationale["selected_approach"] == "deterministic_fast_path"

    plan_steps = planner.create_plan(
        goal="Summarize quarterly project milestones",
        available_tools=[calc_schema],
        conversation_context=[],
        memory_context={
            "procedural": [{"procedure_key": "milestone_summary", "version": 1, "confidence": 0.85, "description": "Summarize", "steps_template": ["Step 1"]}],
            "avoided_procedures": [{"procedure_key": "bad_proc", "version": 1, "reason": "Unreliable"}],
            "failure_warnings": [{"failure_category": "timeout", "persistence": "transient", "recommendation": "Keep bounded"}],
            "provenance_summary": [{"tier": "procedural", "key": "milestone_summary", "version": 1}],
        },
    )
    assert len(plan_steps) >= 1
    assert planner.last_planning_rationale["selected_approach"] == "procedural_reuse"
    assert len(planner.last_planning_rationale["avoided_procedures"]) == 1
    assert planner.last_planning_rationale["failure_warnings_count"] == 1
