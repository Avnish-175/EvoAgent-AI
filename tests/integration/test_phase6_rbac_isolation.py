"""Integration tests for Phase 6.1 RBAC, cross-user isolation, and API security."""

from fastapi.testclient import TestClient

from app.api.dependencies import get_semantic_memory
from app.core.config import Settings, get_settings
from app.db.models import LearningProposalModel
from app.db.session import get_db
from app.main import app
from app.memory.procedural import PostgresProceduralMemory, ProcedureTemplate
from tests.conftest import MockSemanticMemory


def _register_and_headers(client: TestClient, email: str, username: str, password: str = "Secret123!"):
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "username": username, "password": password},
    )
    assert resp.status_code == 201
    token = resp.json()["access_token"]
    user = resp.json()["user"]
    return user, {"Authorization": f"Bearer {token}"}


def test_rbac_and_cross_user_data_isolation(db_session):
    test_settings = Settings(
        auth_secret_key="integration-test-secret-key-32bytes",
        operator_api_key="op-key-123",
    )
    mock_sem = MockSemanticMemory(available=True)

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_semantic_memory] = lambda: mock_sem

    try:
        client = TestClient(app)

        # Unauthenticated requests must return 401
        assert client.get("/api/v1/tasks").status_code == 401
        assert client.get("/api/v1/auth/me").status_code == 401

        alice, alice_hdrs = _register_and_headers(client, "alice@test.io", "alice")
        bob, bob_hdrs = _register_and_headers(client, "bob@test.io", "bob")

        # 1. Cross-user task & session isolation
        t_resp = client.post(
            "/api/v1/tasks",
            json={"goal": "Alice private goal", "session_id": "alice-sess"},
            headers=alice_hdrs,
        )
        assert t_resp.status_code == 201
        alice_task_id = t_resp.json()["id"]

        # Bob cannot view Alice's task, history, or list it
        assert client.get(f"/api/v1/tasks/{alice_task_id}", headers=bob_hdrs).status_code == 403
        assert client.get(f"/api/v1/tasks/{alice_task_id}/history", headers=bob_hdrs).status_code == 403
        assert client.get("/api/v1/tasks", headers=bob_hdrs).json() == []
        assert client.get("/api/v1/sessions/alice-sess/messages", headers=bob_hdrs).status_code == 403

        # 2. Private vs Global procedural memory isolation
        proc_mem = PostgresProceduralMemory(db_session)
        proc_mem.register_procedure(
            ProcedureTemplate(
                user_id=alice["id"],
                is_global=False,
                procedure_key="alice_private_proc",
                description="Calculate Alice private tax formula",
                steps_template=["Step 1"],
                is_active=True,
                is_approved=True,
            )
        )
        proc_mem.register_procedure(
            ProcedureTemplate(
                user_id=None,
                is_global=True,
                procedure_key="global_calc_proc",
                description="Calculate global arithmetic formula",
                steps_template=["Use calculator"],
                is_active=True,
                is_approved=True,
            )
        )

        bob_procs = client.get("/api/v1/memory/procedures", headers=bob_hdrs).json()
        bob_keys = {p["procedure_key"] for p in bob_procs}
        assert "global_calc_proc" in bob_keys
        assert "alice_private_proc" not in bob_keys

        # 3. Learning proposal isolation & RBAC
        alice_prop = LearningProposalModel(
            user_id=alice["id"],
            artifact_type="skill",
            artifact_key="alice_skill",
            title="Alice Skill",
            description="Private",
            proposed_version=1,
            status="pending",
            confidence_score=0.8,
            evidence_count=2,
            supporting_episode_ids=[],
            payload_json={"steps_template": ["Step 1"]},
        )
        db_session.add(alice_prop)
        db_session.commit()
        db_session.refresh(alice_prop)

        assert client.get(f"/api/v1/learning/proposals/{alice_prop.id}", headers=bob_hdrs).status_code == 404
        assert client.get(f"/api/v1/learning/proposals/{alice_prop.id}", headers=alice_hdrs).status_code == 200

        # Normal user cannot approve/activate proposals, trigger scheduler, or access admin endpoints
        assert client.post(
            f"/api/v1/learning/proposals/{alice_prop.id}/approve", headers=alice_hdrs
        ).status_code == 403
        assert client.post("/api/v1/learning/scheduler/trigger", headers=alice_hdrs).status_code == 403
        assert client.get("/api/v1/auth/users", headers=alice_hdrs).status_code == 403

        # Promote Bob to operator -> can approve, but still cannot access admin /auth/users
        from app.services.auth_service import AuthService
        AuthService(db_session, test_settings).update_user_role(bob["id"], "operator")

        assert client.post(
            f"/api/v1/learning/proposals/{alice_prop.id}/approve", headers=bob_hdrs
        ).status_code == 200
        assert client.get("/api/v1/auth/users", headers=bob_hdrs).status_code == 403

        # Promote Alice to admin -> can list users and change roles, but cannot demote self
        AuthService(db_session, test_settings).update_user_role(alice["id"], "admin")
        assert client.get("/api/v1/auth/users", headers=alice_hdrs).status_code == 200
        assert client.patch(
            f"/api/v1/auth/users/{alice['id']}/role",
            json={"role": "user"},
            headers=alice_hdrs,
        ).status_code == 409
    finally:
        app.dependency_overrides.clear()
