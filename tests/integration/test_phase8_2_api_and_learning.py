"""Integration tests for Phase 8.2 Research/Workflows APIs and Workflow Learning."""

from fastapi.testclient import TestClient

from app.api.dependencies import get_db
from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import (
    EpisodicMemoryModel,
    LearningProposalModel,
    SessionModel,
    TaskModel,
    UserModel,
    WorkflowModel,
)
from app.main import app
from app.services.auth_service import AuthService
from app.services.learning_service import LearningService
from app.tools.calculator import CalculatorTool
from app.tools.registry import ToolRegistry
from tests.conftest import MockSemanticMemory


def _register_and_login(client: TestClient, email: str, username: str) -> dict:
    client.post(
        "/api/v1/auth/register",
        json={"email": email, "username": username, "password": "StrongPassword123!"},
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"username_or_email": email, "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_research_and_workflow_api_user_isolation(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        headers_a = _register_and_login(client, "api_a@example.com", "api_a")
        headers_b = _register_and_login(client, "api_b@example.com", "api_b")

        # 1. Research search (unconfigured provider returns clear unavailable status)
        res_resp = client.post(
            "/api/v1/research/search",
            json={"query": "SQLAlchemy 2.0", "max_results": 3, "fetch_pages": False},
            headers=headers_a,
        )
        assert res_resp.status_code == 200
        research_id = res_resp.json()["id"]
        assert res_resp.json()["status"] == "unavailable"

        # User B cannot read User A's research record
        other_res = client.get(f"/api/v1/research/{research_id}", headers=headers_b)
        assert other_res.status_code == 404

        # 2. Create, execute, update, rollback workflow as User A
        wf_resp = client.post(
            "/api/v1/workflows",
            json={
                "name": "Calc Workflow",
                "description": "Adds two numbers",
                "definition": {
                    "input_schema": {},
                    "steps": [
                        {
                            "step_id": 1,
                            "name": "Sum",
                            "tool_name": "calculator",
                            "params": {"expression": "15 + 27"},
                            "depends_on": [],
                            "required": True,
                        }
                    ],
                    "output_mapping": {"answer": "{{step_1.output}}"},
                    "max_steps": 5,
                    "max_duration_seconds": 30,
                },
            },
            headers=headers_a,
        )
        assert wf_resp.status_code == 201
        wf_id = wf_resp.json()["id"]

        # User B cannot read or execute User A's workflow
        assert client.get(f"/api/v1/workflows/{wf_id}", headers=headers_b).status_code == 403
        assert (
            client.post(f"/api/v1/workflows/{wf_id}/execute", json={"inputs": {}}, headers=headers_b).status_code
            == 403
        )

        # User A executes workflow
        exec_resp = client.post(
            f"/api/v1/workflows/{wf_id}/execute",
            json={"inputs": {}},
            headers=headers_a,
        )
        assert exec_resp.status_code == 200
        assert exec_resp.json()["status"] == "completed"
        assert str(exec_resp.json()["outputs_json"]["answer"]) == "42"

        # History endpoint
        hist_resp = client.get(f"/api/v1/workflows/{wf_id}/history", headers=headers_a)
        assert hist_resp.status_code == 200
        assert len(hist_resp.json()) == 1
    finally:
        app.dependency_overrides.clear()


def test_workflow_learning_requires_repeated_evidence_and_approval(db_session):
    auth = AuthService(db=db_session, settings=Settings())
    user = auth.register_user("learn_wf@example.com", "learn_wf", "StrongPassword123!")
    session = SessionModel(user_id=user.id, title="Workflow learning test")
    db_session.add(session)
    db_session.flush()

    # Seed two validated completed tasks + episodic memories with the same multi-step tool sequence
    for idx in range(2):
        task = TaskModel(
            user_id=user.id,
            session_id=session.id,
            goal=f"Calculate metrics batch {idx}",
            status="completed",
            plan_json=[
                {"step_id": 1, "description": "Compute sum", "action_type": "tool", "tool_name": "calculator", "tool_params": {"expression": "2+2"}},
                {"step_id": 2, "description": "Compute product", "action_type": "tool", "tool_name": "calculator", "tool_params": {"expression": "3*3"}, "depends_on": [1]},
            ],
            final_response="Done",
        )
        db_session.add(task)
        db_session.flush()
        ep = EpisodicMemoryModel(
            task_id=task.id,
            session_id=session.id,
            user_id=user.id,
            goal=task.goal,
            plan_summary="calculator -> calculator",
            outcome="completed",
            final_response_summary="Done",
            evaluation_json={"success": True, "score": 0.92},
            reflection_json={"lesson": "Sequential calculator steps succeeded."},
        )
        db_session.add(ep)

    # Also seed a failed episode that must be excluded from workflow proposals
    failed_task = TaskModel(
        user_id=user.id,
        session_id=session.id,
        goal="Failed math run",
        status="failed",
        plan_json=[
            {"step_id": 1, "description": "Fail", "action_type": "tool", "tool_name": "calculator", "tool_params": {"expression": "1/0"}},
            {"step_id": 2, "description": "Skip", "action_type": "tool", "tool_name": "calculator", "tool_params": {"expression": "2+2"}},
        ],
    )
    db_session.add(failed_task)
    db_session.flush()
    db_session.add(
        EpisodicMemoryModel(
            task_id=failed_task.id,
            session_id=session.id,
            user_id=user.id,
            goal=failed_task.goal,
            plan_summary="calculator -> calculator",
            outcome="failed",
            evaluation_json={"success": False, "score": 0.1},
        )
    )
    db_session.commit()

    registry = ToolRegistry(
        safety_policy=SafetyPolicy(allowed_tools=["calculator"]),
    )
    registry.register(CalculatorTool())
    learning_svc = LearningService(
        db=db_session,
        semantic_memory=MockSemanticMemory(),
        tool_registry=registry,
        settings=Settings(),
    )

    run = learning_svc.run_learning_cycle(
        trigger_source="test",
        user_id=user.id,
        idempotency_key="wf-learn-cycle-1",
    )
    assert run.status == "completed"

    wf_proposals = (
        db_session.query(LearningProposalModel)
        .filter(
            LearningProposalModel.user_id == user.id,
            LearningProposalModel.artifact_type == "workflow",
        )
        .all()
    )
    assert len(wf_proposals) == 1
    proposal = wf_proposals[0]
    assert proposal.status == "pending"

    # Not activated yet -> no WorkflowModel materialized
    assert db_session.query(WorkflowModel).filter(WorkflowModel.user_id == user.id).count() == 0

    # Approve and activate -> private WorkflowModel created
    learning_svc.approve_proposal(proposal.id, actor_user=user, notes="Looks good")
    version = learning_svc.activate_proposal(proposal.id, actor_user=user)
    assert version.status == "activated"

    wf = db_session.query(WorkflowModel).filter(WorkflowModel.user_id == user.id).first()
    assert wf is not None
    assert wf.is_learned is True
    assert wf.is_approved is True
    assert wf.user_id == user.id
