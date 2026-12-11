"""Integration tests for full task -> memory -> feedback -> learning -> reuse lifecycle and API routes."""

from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_current_user,
    get_episodic_memory,
    get_learning_service,
    get_procedural_memory,
    get_semantic_memory,
    get_task_service,
    get_working_memory,
    require_operator_auth,
)
from app.core.config import Settings
from app.db.models import LearningProposalModel, UserModel
from app.db.session import get_db
from app.main import app
from app.memory.episodic import PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory
from app.memory.working import WorkingMemory
from app.schemas.feedback import FeedbackCreateRequest
from app.services.learning_service import LearningService
from app.services.task_service import TaskService
from app.tools.registry import build_default_tool_registry
from tests.conftest import MockLLMProvider, MockSemanticMemory


def _build_task_service(db_session, llm, semantic_mem, learning_service=None):
    settings = Settings(
        memory_episodic_top_k=3,
        memory_semantic_top_k=3,
        memory_procedural_top_k=2,
        memory_max_context_chars=2000,
    )
    registry = build_default_tool_registry(settings)
    return TaskService(
        db=db_session,
        settings=settings,
        tool_registry=registry,
        working_memory=WorkingMemory(),
        semantic_memory=semantic_mem,
        episodic_memory=PostgresEpisodicMemory(db_session),
        procedural_memory=PostgresProceduralMemory(db_session),
        learning_service=learning_service or LearningService(db_session),
    )


def test_full_lifecycle_task_memory_feedback_learning_and_skill_reuse(
    db_session, monkeypatch
):
    mock_llm = MockLLMProvider()
    mock_sem = MockSemanticMemory(available=True)

    # Patch get_llm_provider inside task_service so AgentOrchestrator uses MockLLMProvider
    monkeypatch.setattr(
        "app.services.task_service.get_llm_provider",
        lambda settings=None, model_override=None: mock_llm,
    )

    task_service = _build_task_service(db_session, mock_llm, mock_sem)
    learning_service = LearningService(db_session)

    owner = UserModel(
        id="u-e2e-1",
        email="e2e@test.local",
        username="e2e_user",
        password_hash="not-used",
        role="user",
        is_active=True,
    )
    db_session.add(owner)
    db_session.commit()

    # 1-4. Create & submit two similar tasks to build validated episodic evidence
    t1 = task_service.create_task(
        "Calculate compound interest rate", session_id="sess-e2e", user_id=owner.id
    )
    t1_done = task_service.submit_task(t1.id, user_id=owner.id)
    assert t1_done.status == "completed"
    assert len(mock_sem.items) == 1  # Semantic insight stored

    # 5-6. Submit feedback (triggers idempotent feedback learning cycle)
    task_service.add_feedback(
        t1.id,
        FeedbackCreateRequest(rating=5, is_helpful=True, comment="Accurate"),
        user_id=owner.id,
    )

    # Second similar task produces enough evidence for a pending skill proposal
    t2 = task_service.create_task(
        "Calculate compound interest rate", session_id="sess-e2e", user_id=owner.id
    )
    t2_done = task_service.submit_task(t2.id, user_id=owner.id)
    assert t2_done.status == "completed"

    # 7. Verify pending skill proposal was generated
    proposals, total = learning_service.list_proposals(
        status="pending", artifact_type="skill", user_id=owner.id
    )
    assert total >= 1
    prop = proposals[0]
    assert prop.status == "pending"

    # 8-9. Approve and activate skill
    learning_service.approve_proposal(prop.id, reviewed_by="reviewer")
    _, version = learning_service.activate_proposal(prop.id, activated_by="reviewer")
    assert version.is_active is True

    # 10. Later similar task retrieves and reuses the approved skill in planner prompt
    t3 = task_service.create_task(
        "Calculate compound interest rate", session_id="sess-e2e", user_id=owner.id
    )
    t3_done = task_service.submit_task(t3.id, user_id=owner.id)
    assert t3_done.status == "completed"

    # Verify planner prompt included the approved procedure/skill guidance
    planner_prompts = [p for p in mock_llm.recorded_prompts if "Approved Procedures:" in p]
    assert len(planner_prompts) >= 1


def test_optional_learning_failure_does_not_break_task_execution(db_session, monkeypatch):
    mock_llm = MockLLMProvider()
    mock_sem = MockSemanticMemory(available=False)  # Also tests ChromaDB offline!

    monkeypatch.setattr(
        "app.services.task_service.get_llm_provider",
        lambda settings=None, model_override=None: mock_llm,
    )

    failing_learning = LearningService(db_session)
    monkeypatch.setattr(
        failing_learning,
        "run_learning_cycle",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("Simulated learning crash")),
    )

    task_service = _build_task_service(
        db_session, mock_llm, mock_sem, learning_service=failing_learning
    )
    t = task_service.create_task("Calculate 2 + 2", session_id="sess-resilient")
    done = task_service.submit_task(t.id)

    assert done.status == "completed"
    assert done.final_response is not None


def test_learning_and_memory_api_endpoints(db_session):
    working = WorkingMemory()
    semantic = MockSemanticMemory(available=True)
    operator_user = UserModel(
        id="op-test-1",
        email="op@test.local",
        username="op_test",
        password_hash="not-used",
        role="operator",
        is_active=True,
    )
    db_session.add(operator_user)
    db_session.commit()

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: operator_user
    app.dependency_overrides[require_operator_auth] = lambda: operator_user
    app.dependency_overrides[get_working_memory] = lambda: working
    app.dependency_overrides[get_semantic_memory] = lambda: semantic
    app.dependency_overrides[get_episodic_memory] = lambda: PostgresEpisodicMemory(db_session)
    app.dependency_overrides[get_procedural_memory] = lambda: PostgresProceduralMemory(db_session)
    app.dependency_overrides[get_learning_service] = lambda: LearningService(db_session)
    app.dependency_overrides[get_task_service] = lambda: _build_task_service(
        db_session, MockLLMProvider(), semantic
    )

    try:
        client = TestClient(app)

        # Unsupported artifact_type rejected with 422
        bad_resp = client.get("/api/v1/learning/proposals?artifact_type=invalid_type")
        assert bad_resp.status_code == 422

        # Seed a pending proposal directly in test DB
        prop = LearningProposalModel(
            artifact_type="skill",
            artifact_key="api_test_skill",
            title="API Test Skill",
            description="Test skill",
            proposed_version=1,
            status="pending",
            confidence_score=0.8,
            evidence_count=2,
            supporting_episode_ids=["ep-1", "ep-2"],
            payload_json={"steps_template": ["Step A"]},
        )
        db_session.add(prop)
        db_session.commit()
        db_session.refresh(prop)

        # Cannot activate before approval (409)
        act_fail = client.post(f"/api/v1/learning/proposals/{prop.id}/activate")
        assert act_fail.status_code == 409

        # Approve then activate
        app_ok = client.post(f"/api/v1/learning/proposals/{prop.id}/approve")
        assert app_ok.status_code == 200
        assert app_ok.json()["status"] == "approved"

        act_ok = client.post(f"/api/v1/learning/proposals/{prop.id}/activate")
        assert act_ok.status_code == 200
        version_id = act_ok.json()["version"]["id"]

        # Overview & skills endpoints
        ov = client.get("/api/v1/learning/overview")
        assert ov.status_code == 200

        skills = client.get("/api/v1/learning/skills")
        assert skills.status_code == 200
        assert skills.json()["total"] == 1

        # Rollback via API
        rb = client.post(
            f"/api/v1/learning/versions/{version_id}/rollback",
            json={"reason": "API test rollback"},
        )
        assert rb.status_code == 200
        assert rb.json()["is_active"] is False

        # Memory overview
        mem_ov = client.get("/api/v1/memory/overview")
        assert mem_ov.status_code == 200
        assert mem_ov.json()["episodic_memory"]["status"] == "implemented"
    finally:
        app.dependency_overrides.clear()
