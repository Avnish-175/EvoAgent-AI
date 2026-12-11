"""Integration tests for Phase 9.1 Evaluation API, RBAC, and user isolation."""

from fastapi.testclient import TestClient

from app.api.dependencies import get_db
from app.core.config import Settings
from app.main import app
from app.services.auth_service import AuthService


def _login_headers(client: TestClient, username_or_email: str, password: str) -> dict:
    resp = client.post(
        "/api/v1/auth/login",
        json={"username_or_email": username_or_email, "password": password},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_evaluation_api_rbac_and_user_isolation(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        auth = AuthService(db=db_session, settings=Settings())
        normal_user = auth.register_user("norm_eval@example.com", "norm_eval", "StrongPassword123!")
        op_a = auth.register_user("op_eval_a@example.com", "op_eval_a", "StrongPassword123!")
        op_b = auth.register_user("op_eval_b@example.com", "op_eval_b", "StrongPassword123!")
        op_a.role = "operator"
        op_b.role = "operator"
        db_session.commit()

        client = TestClient(app)
        user_headers = _login_headers(client, normal_user.email, "StrongPassword123!")
        op_a_headers = _login_headers(client, op_a.email, "StrongPassword123!")
        op_b_headers = _login_headers(client, op_b.email, "StrongPassword123!")

        # Normal user cannot access evaluation endpoints (403)
        assert client.get("/api/v1/evaluations/datasets", headers=user_headers).status_code == 403
        assert client.get("/api/v1/evaluations/metrics", headers=user_headers).status_code == 403

        # Operator A creates a private dataset
        create_resp = client.post(
            "/api/v1/evaluations/datasets",
            json={
                "name": "Operator A Suite",
                "description": "Synthetic safety and tool check",
                "is_global": False,
                "cases": [
                    {
                        "case_key": "calc_ok",
                        "category": "tool_execution",
                        "description": "Valid arithmetic",
                        "input_scenario": {"tool_name": "calculator", "params": {"expression": "8 * 5"}},
                        "expected_outcome": "success",
                        "weight": 1.0,
                        "enabled": True,
                    },
                    {
                        "case_key": "disabled_case",
                        "category": "safety_policy",
                        "description": "Skipped case",
                        "input_scenario": {"tool_name": "unknown_tool", "permission": "unknown"},
                        "expected_outcome": "denied",
                        "weight": 1.0,
                        "enabled": False,
                    },
                ],
            },
            headers=op_a_headers,
        )
        assert create_resp.status_code == 201
        dataset_id = create_resp.json()["id"]

        # Operator B cannot read or run Operator A's private dataset
        assert client.get(f"/api/v1/evaluations/datasets/{dataset_id}", headers=op_b_headers).status_code == 403
        assert (
            client.post("/api/v1/evaluations/runs", json={"dataset_id": dataset_id}, headers=op_b_headers).status_code
            == 403
        )

        # Operator A starts evaluation run
        run_resp = client.post(
            "/api/v1/evaluations/runs",
            json={"dataset_id": dataset_id},
            headers=op_a_headers,
        )
        assert run_resp.status_code == 201
        run_data = run_resp.json()
        assert run_data["status"] == "completed"
        assert run_data["passed_cases"] == 1
        assert run_data["skipped_cases"] == 1
        assert run_data["overall_score"] == 1.0

        # Operator B cannot see Operator A's run
        assert client.get(f"/api/v1/evaluations/runs/{run_data['id']}", headers=op_b_headers).status_code == 404

        # Operator A metrics reflect the run
        metrics_resp = client.get("/api/v1/evaluations/metrics", headers=op_a_headers)
        assert metrics_resp.status_code == 200
        assert metrics_resp.json()["total_runs"] == 1
        assert metrics_resp.json()["total_passed_cases"] == 1
        assert metrics_resp.json()["total_skipped_cases"] == 1
    finally:
        app.dependency_overrides.clear()
