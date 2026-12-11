"""Integration tests for Phase 5 API endpoints, operator auth, and scheduler/job controls."""

from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_current_user,
    get_job_manager,
    get_learning_service,
    get_scheduled_learning_service,
)
from app.core.config import Settings, get_settings
from app.db.models import UserModel
from app.db.session import get_db
from app.learning.job_manager import BackgroundJobManager
from app.learning.scheduler import ScheduledLearningService
from app.main import app
from app.services.learning_service import LearningService
from tests.conftest import MockSemanticMemory


def test_phase5_scheduler_auth_and_endpoints(db_session):
    test_settings = Settings(
        operator_api_key="test-secret-key",
        learning_scheduler_enabled=False,
        learning_max_retries=2,
    )
    mock_sem = MockSemanticMemory(available=True)
    reader_user = UserModel(
        id="reader-1",
        email="reader@test.local",
        username="reader",
        password_hash="not-used",
        role="user",
        is_active=True,
    )
    db_session.add(reader_user)
    db_session.commit()

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_current_user] = lambda: reader_user
    app.dependency_overrides[get_learning_service] = lambda: LearningService(db_session)
    app.dependency_overrides[get_job_manager] = lambda: BackgroundJobManager(
        db=db_session, max_retries=2, backoff_seconds=10
    )
    app.dependency_overrides[get_scheduled_learning_service] = (
        lambda: ScheduledLearningService(
            db=db_session, settings=test_settings, semantic_memory=mock_sem
        )
    )

    try:
        client = TestClient(app)

        # Public read endpoints work without auth
        st = client.get("/api/v1/learning/scheduler/status")
        assert st.status_code == 200
        assert st.json()["enabled"] is False

        # Protected endpoints reject missing or invalid API key
        unauth = client.post("/api/v1/learning/scheduler/trigger")
        assert unauth.status_code == 401

        bad_auth = client.put(
            "/api/v1/learning/scheduler/config",
            json={"enabled": True},
            headers={"X-API-Key": "wrong-key"},
        )
        assert bad_auth.status_code == 401

        # Authorized config update & manual trigger succeed
        ok_cfg = client.put(
            "/api/v1/learning/scheduler/config",
            json={"enabled": True, "interval_hours": 12},
            headers={"X-API-Key": "test-secret-key"},
        )
        assert ok_cfg.status_code == 200
        assert ok_cfg.json()["enabled"] is True
        assert ok_cfg.json()["interval_hours"] == 12

        trig = client.post(
            "/api/v1/learning/scheduler/trigger",
            headers={"Authorization": "Bearer test-secret-key"},
        )
        assert trig.status_code == 200
        job_id = trig.json()["job_id"]

        # Jobs & consolidation & trends endpoints
        jobs_resp = client.get("/api/v1/learning/jobs")
        assert jobs_resp.status_code == 200
        assert jobs_resp.json()["total"] == 1

        job_detail = client.get(f"/api/v1/learning/jobs/{job_id}")
        assert job_detail.status_code == 200
        assert job_detail.json()["status"] == "completed"

        # Completed job cannot be retried (409)
        retry_conflict = client.post(
            f"/api/v1/learning/jobs/{job_id}/retry",
            headers={"X-API-Key": "test-secret-key"},
        )
        assert retry_conflict.status_code == 409

        cons_ov = client.get("/api/v1/learning/consolidation/overview")
        assert cons_ov.status_code == 200

        cons_list = client.get("/api/v1/learning/consolidation/insights")
        assert cons_list.status_code == 200

        trends = client.get("/api/v1/learning/strategies/trends")
        assert trends.status_code == 200
    finally:
        app.dependency_overrides.clear()
