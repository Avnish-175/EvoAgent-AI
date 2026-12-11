"""Phase 7.1 reliability, Ollama/ChromaDB failure, CSRF, and admin bootstrap tests."""

from typing import Any, Dict

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.bootstrap import bootstrap_initial_admin
from app.core.config import Settings, get_settings
from app.core.safety import SafetyPolicy
from app.db.models import ToolApprovalModel, UserModel
from app.db.session import get_db
from app.llm.base import LLMProviderError
from app.llm.ollama_client import OllamaClient
from app.main import app
from app.memory.base import MemoryItem, MemoryQuery
from app.memory.semantic import SemanticMemoryStore
from app.services.approval_service import ApprovalService
from app.tools.base import BaseTool, ToolResult
from app.tools.registry import ToolRegistry


def test_ollama_client_error_handling_and_retries(monkeypatch):
    client = OllamaClient(base_url="http://127.0.0.1:11434", model="qwen2.5:1.5b", max_retries=1)

    # 1. Model unavailable (404)
    def _mock_404(*_args, **_kwargs):
        req = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
        return httpx.Response(404, request=req, json={"error": "model not found"})

    monkeypatch.setattr(client._client, "post", _mock_404)
    with pytest.raises(LLMProviderError, match="not available"):
        client.generate("hello")

    # 2. Malformed non-JSON response
    def _mock_bad_json(*_args, **_kwargs):
        req = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
        return httpx.Response(200, request=req, text="not-json")

    monkeypatch.setattr(client._client, "post", _mock_bad_json)
    with pytest.raises(LLMProviderError, match="malformed"):
        client.generate("hello")

    # 3. Transient timeout then success on retry
    calls = {"n": 0}

    def _mock_retry(*_args, **_kwargs):
        calls["n"] += 1
        req = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")
        if calls["n"] == 1:
            raise httpx.TimeoutException("timeout", request=req)
        return httpx.Response(
            200,
            request=req,
            json={"model": "qwen2.5:1.5b", "message": {"content": "Recovered"}},
        )

    monkeypatch.setattr(client._client, "post", _mock_retry)
    res = client.generate("hello")
    assert res.content == "Recovered"
    assert calls["n"] == 2
    client.close()


def test_semantic_memory_user_isolation_and_corrupt_recovery():
    store = SemanticMemoryStore(persist_directory="./tmp_unused", collection_name="test")

    class _FakeCollection:
        def count(self):
            return 2

        def query(self, **_kwargs):
            raise RuntimeError("Simulated corrupted HNSW index")

    store._collection = _FakeCollection()
    # Corrupted query must return [] safely, never raising or leaking another user's data
    assert store.retrieve(MemoryQuery(query_text="secret", user_id="u-1")) == []


def test_csrf_protection_and_password_change_invalidation(db_session):
    test_settings = Settings(
        auth_secret_key="phase7-csrf-secret-key-32bytes-long",
        auth_cookie_secure=False,
    )
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: test_settings

    try:
        client = TestClient(app)

        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "csrf@test.io",
                "username": "csrf_user",
                "password": "Password123!",
            },
        )
        assert reg.status_code == 201
        csrf_cookie = client.cookies.get(test_settings.auth_csrf_cookie_name)
        assert csrf_cookie

        # Cookie-authenticated POST without X-CSRF-Token must be blocked (403)
        no_csrf = client.post("/api/v1/tasks", json={"goal": "Test CSRF"})
        assert no_csrf.status_code == 403

        # With matching X-CSRF-Token header -> succeeds (201)
        with_csrf = client.post(
            "/api/v1/tasks",
            json={"goal": "Test CSRF"},
            headers={"X-CSRF-Token": csrf_cookie},
        )
        assert with_csrf.status_code == 201

        # Password change revokes current session token
        bearer = reg.json()["access_token"]
        chg = client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "Password123!", "new_password": "NewPassword456!"},
            headers={"Authorization": f"Bearer {bearer}"},
        )
        assert chg.status_code == 204

        # Old bearer token is now rejected (401)
        me_after = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {bearer}"},
        )
        assert me_after.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_initial_admin_bootstrap(db_session):
    missing_cfg = Settings(initial_admin_email="", initial_admin_username="", initial_admin_password="")
    with pytest.raises(ValueError):
        bootstrap_initial_admin(db_session, missing_cfg)

    cfg = Settings(
        initial_admin_email="admin@evoagent.local",
        initial_admin_username="root_admin",
        initial_admin_password="AdminPassword123!",
    )
    created, msg = bootstrap_initial_admin(db_session, cfg)
    assert created is True
    assert "Created initial admin" in msg

    admin = db_session.query(UserModel).filter(UserModel.role == "admin").first()
    assert admin is not None
    assert admin.username == "root_admin"

    # Idempotent: second run refuses to overwrite/duplicate
    created2, msg2 = bootstrap_initial_admin(db_session, cfg)
    assert created2 is False
    assert "already exists" in msg2


def test_pending_approval_survives_service_restart(db_session):
    user = UserModel(
        id="u-restart",
        email="restart@test.local",
        username="restart_user",
        password_hash="not-used",
        role="user",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()

    class _MockExt(BaseTool):
        name = "ext_ping"
        description = "Mock external ping"
        permission = "external_write"
        is_external = True
        idempotent = True

        def execute(self, params: Dict[str, Any]) -> ToolResult:
            return ToolResult(tool_name=self.name, success=True, output={"pong": True})

    reg1 = ToolRegistry(SafetyPolicy(allowed_tools=["ext_ping"]))
    reg1.register(_MockExt())
    svc1 = ApprovalService(db_session, reg1)
    req = svc1.create_approval_request(
        user_id=user.id,
        tool_name="ext_ping",
        action_description="Ping external endpoint",
        arguments={"host": "local"},
    )

    # Simulate app restart with fresh ToolRegistry & ApprovalService instance
    reg2 = ToolRegistry(SafetyPolicy(allowed_tools=["ext_ping"]))
    reg2.register(_MockExt())
    svc2 = ApprovalService(db_session, reg2)

    pending, total = svc2.list_pending(user_id=user.id)
    assert total == 1
    assert pending[0].id == req.id

    done = svc2.approve_and_execute(req.id, reviewer=user)
    assert done.status == "executed"
