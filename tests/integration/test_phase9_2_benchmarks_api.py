"""Integration tests for Phase 9.2 Benchmark API, RBAC, and user isolation."""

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


def test_benchmark_api_workflow_and_isolation(db_session):
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        auth = AuthService(db=db_session, settings=Settings())
        normal_user = auth.register_user("bm_norm@example.com", "bm_norm", "StrongPassword123!")
        op_a = auth.register_user("bm_op_a@example.com", "bm_op_a", "StrongPassword123!")
        op_b = auth.register_user("bm_op_b@example.com", "bm_op_b", "StrongPassword123!")
        op_a.role = "operator"
        op_b.role = "operator"
        db_session.commit()

        client = TestClient(app)
        user_headers = _login_headers(client, normal_user.email, "StrongPassword123!")
        op_a_headers = _login_headers(client, op_a.email, "StrongPassword123!")
        op_b_headers = _login_headers(client, op_b.email, "StrongPassword123!")

        assert client.get("/api/v1/benchmarks/datasets", headers=user_headers).status_code == 403

        list_resp = client.get("/api/v1/benchmarks/datasets?dataset_type=builtin", headers=op_a_headers)
        assert list_resp.status_code == 200
        datasets = list_resp.json()
        assert len(datasets) == 2
        core_id = next(d["id"] for d in datasets if d["name"] == "EvoAgent Core Benchmark Suite")

        details_resp = client.get(f"/api/v1/benchmarks/datasets/{core_id}", headers=op_a_headers)
        assert details_resp.status_code == 200
        assert details_resp.json()["case_count"] == 18

        run_1 = client.post(
            "/api/v1/benchmarks/runs",
            json={"dataset_id": core_id, "difficulties": ["easy"], "strategy_version": "s1"},
            headers=op_a_headers,
        )
        assert run_1.status_code == 201
        run_2 = client.post(
            "/api/v1/benchmarks/runs",
            json={"dataset_id": core_id, "difficulties": ["easy"], "strategy_version": "s2"},
            headers=op_a_headers,
        )
        assert run_2.status_code == 201

        # Operator B cannot inspect or compare Operator A's runs
        assert client.get(f"/api/v1/benchmarks/runs/{run_1.json()['id']}", headers=op_b_headers).status_code == 404

        cmp_resp = client.post(
            "/api/v1/benchmarks/compare",
            json={"baseline_run_id": run_1.json()["id"], "candidate_run_id": run_2.json()["id"]},
            headers=op_a_headers,
        )
        assert cmp_resp.status_code == 200
        assert cmp_resp.json()["comparable"] is True
    finally:
        app.dependency_overrides.clear()
