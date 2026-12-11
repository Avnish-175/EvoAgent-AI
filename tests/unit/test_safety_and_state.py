"""Unit tests for learning safety, state transitions, idempotency, and tool safety."""

import pytest

from app.core.safety import SafetyPolicy
from app.db.models import LearningProposalModel, LearningRunModel, LearningVersionModel
from app.services.learning_service import (
    LearningService,
    LearningStateError,
)
from app.tools.calculator import CalculatorTool


def _make_proposal(db, key="safe_skill", artifact_type="skill", status="pending", version=1):
    prop = LearningProposalModel(
        artifact_type=artifact_type,
        artifact_key=key,
        title=f"Proposal {key}",
        description="Declarative skill",
        proposed_version=version,
        status=status,
        confidence_score=0.8,
        evidence_count=2,
        supporting_episode_ids=["ep-1", "ep-2"],
        payload_json={"steps_template": ["Step 1", "Step 2"]},
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    return prop


def test_proposal_approval_required_before_activation(db_session):
    service = LearningService(db_session)

    pending = _make_proposal(db_session, key="skill_pending", status="pending")
    with pytest.raises(LearningStateError):
        service.activate_proposal(pending.id, activated_by="tester")

    rejected = _make_proposal(db_session, key="skill_rejected", status="pending")
    service.reject_proposal(rejected.id, reviewed_by="tester", notes="Not useful")
    with pytest.raises(LearningStateError):
        service.activate_proposal(rejected.id, activated_by="tester")


def test_unsupported_artifact_type_rejected(db_session):
    service = LearningService(db_session)
    bad = _make_proposal(db_session, key="bad_art", artifact_type="shell_script", status="approved")
    with pytest.raises(LearningStateError):
        service.activate_proposal(bad.id, activated_by="tester")


def test_single_active_version_and_rollback_preserves_history(db_session):
    service = LearningService(db_session)

    p1 = _make_proposal(db_session, key="math_skill", status="pending", version=1)
    service.approve_proposal(p1.id, reviewed_by="admin")
    _, v1 = service.activate_proposal(p1.id, activated_by="admin")
    assert v1.version == 1
    assert v1.is_active is True

    p2 = _make_proposal(db_session, key="math_skill", status="pending", version=2)
    service.approve_proposal(p2.id, reviewed_by="admin")
    _, v2 = service.activate_proposal(p2.id, activated_by="admin")
    assert v2.version == 2
    assert v2.is_active is True
    assert v2.parent_version_id == v1.id

    # Only one active version exists
    versions, total = service.list_versions(artifact_type="skill")
    assert total == 2
    assert sum(1 for v in versions if v.is_active) == 1

    # Rollback v2 restores v1 and preserves both records
    restored = service.rollback_version(v2.id, reason="v2 caused errors")
    assert restored.id == v1.id
    assert restored.is_active is True

    v2_refreshed = service.get_version(v2.id)
    assert v2_refreshed.is_active is False
    assert v2_refreshed.status == "rolled_back"
    assert v2_refreshed.rollback_reason == "v2 caused errors"

    p2_refreshed = service.get_proposal(p2.id)
    assert p2_refreshed.status == "rolled_back"


def test_learning_cycle_idempotency(db_session):
    service = LearningService(db_session)

    first = service.run_learning_cycle(task_id="task-idem", feedback_id="fb-1")
    assert first["skipped"] is False

    second = service.run_learning_cycle(task_id="task-idem", feedback_id="fb-1")
    assert second["skipped"] is True

    runs = db_session.query(LearningRunModel).filter(LearningRunModel.task_id == "task-idem").all()
    assert len(runs) == 1


def test_safety_policy_and_calculator_block_unsafe_execution():
    policy = SafetyPolicy(allowed_tools=["calculator"], require_approval_for_external=True)

    assert policy.check_tool_execution("unrestricted_shell").allowed is False
    assert policy.check_tool_execution("arbitrary_python_exec").allowed is False
    assert policy.check_tool_execution("self_source_modification").allowed is False
    assert policy.check_tool_execution("unknown_tool").allowed is False
    assert policy.check_tool_execution("calculator", permission="read").allowed is True

    calc = CalculatorTool()
    ok = calc.execute({"expression": "(10 + 5) * 2"})
    assert ok.success is True
    assert ok.output["result"] == 30

    unsafe = calc.execute({"expression": "__import__('os').system('echo hi')"})
    assert unsafe.success is False
