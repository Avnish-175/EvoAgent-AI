"""Integration tests for LangGraph pause/resume approval workflow and /api/v1/approvals."""

from typing import Any, Dict

from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_current_user,
    get_semantic_memory,
    get_tool_registry,
)
from app.core.config import Settings, get_settings
from app.core.safety import SafetyPolicy
from app.db.models import AuditLogModel, UserModel
from app.db.session import get_db
from app.main import app
from app.memory.episodic import PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory
from app.memory.working import WorkingMemory
from app.services.learning_service import LearningService
from app.services.task_service import TaskService
from app.tools.base import BaseTool, ToolResult
from app.tools.registry import ToolRegistry
from tests.conftest import MockLLMProvider, MockSemanticMemory


class MockExternalNotifyTool(BaseTool):
    name = "notify_webhook"
    description = "Mock external notification tool"
    permission = "external_write"
    is_external = True
    idempotent = True

    def __init__(self) -> None:
        self.executed_payloads = []

    def execute(self, params: Dict[str, Any]) -> ToolResult:
        self.executed_payloads.append(params)
        return ToolResult(
            tool_name=self.name,
            success=True,
            output={"delivered": True, "message": params.get("message")},
        )


def test_langgraph_pause_and_resume_via_approval_api(db_session, monkeypatch):
    ext_tool = MockExternalNotifyTool()
    registry = ToolRegistry(SafetyPolicy(allowed_tools=["notify_webhook"]))
    registry.register(ext_tool)

    mock_llm = MockLLMProvider(
        plan_steps=[
            {
                "step_id": 1,
                "description": "Send external notification",
                "action_type": "tool",
                "tool_name": "notify_webhook",
                "tool_params": {"message": "Deployment complete"},
            }
        ]
    )
    mock_sem = MockSemanticMemory(available=True)

    monkeypatch.setattr(
        "app.services.task_service.get_llm_provider",
        lambda settings=None, model_override=None: mock_llm,
    )

    alice = UserModel(
        id="u-alice-hitl",
        email="alice_hitl@test.local",
        username="alice_hitl",
        password_hash="not-used",
        role="user",
        is_active=True,
    )
    bob = UserModel(
        id="u-bob-hitl",
        email="bob_hitl@test.local",
        username="bob_hitl",
        password_hash="not-used",
        role="user",
        is_active=True,
    )
    db_session.add_all([alice, bob])
    db_session.commit()

    active_user = {"user": alice}
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: active_user["user"]
    app.dependency_overrides[get_tool_registry] = lambda: registry
    app.dependency_overrides[get_semantic_memory] = lambda: mock_sem

    try:
        client = TestClient(app)

        # 1. Submit task requiring external_write -> pauses with awaiting_approval
        task_resp = client.post(
            "/api/v1/tasks/submit",
            json={"goal": "Notify webhook about deployment", "session_id": "sess-hitl"},
        )
        assert task_resp.status_code == 201
        task_data = task_resp.json()
        assert task_data["status"] == "awaiting_approval"
        assert len(ext_tool.executed_payloads) == 0  # Tool did NOT execute yet!

        # 2. Pending approval exists for Alice, not Bob
        pending = client.get("/api/v1/approvals/pending").json()
        assert pending["total"] == 1
        approval_id = pending["items"][0]["id"]

        active_user["user"] = bob
        assert client.get("/api/v1/approvals/pending").json()["total"] == 0
        assert client.post(f"/api/v1/approvals/{approval_id}/approve").status_code == 403

        # 3. Alice approves -> tool executes once -> task resumes and completes
        active_user["user"] = alice
        app_resp = client.post(f"/api/v1/approvals/{approval_id}/approve")
        assert app_resp.status_code == 200
        assert app_resp.json()["status"] == "executed"
        assert len(ext_tool.executed_payloads) == 1

        # Task is now completed
        resumed_task = client.get(f"/api/v1/tasks/{task_data['id']}").json()
        assert resumed_task["status"] == "completed"

        # Audit trail captured requested -> approved -> execution started -> execution completed
        audit_resp = client.get("/api/v1/approvals/audit").json()
        event_types = {e["event_type"] for e in audit_resp["items"]}
        assert "approval.requested" in event_types
        assert "approval.approved" in event_types
        assert "tool.execution.completed" in event_types
    finally:
        app.dependency_overrides.clear()
