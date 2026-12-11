"""Integration tests for Phase 8.1 workspace isolation, APIs, and multi-step tool + approval workflow."""

from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_current_user,
    get_semantic_memory,
    get_tool_registry,
    get_workspace_service,
)
from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import UserModel
from app.db.session import get_db
from app.main import app
from app.services.workspace_service import WorkspaceService
from app.tools.data_analyzer import StructuredDataTool
from app.tools.document_reader import DocumentReaderTool
from app.tools.registry import ToolRegistry
from app.tools.workspace_tools import WorkspaceFilesTool, WorkspaceReportWriterTool
from tests.conftest import MockLLMProvider, MockSemanticMemory


def test_workspace_api_isolation_and_multistep_tool_approval_workflow(
    db_session, tmp_path, monkeypatch
):
    ws = WorkspaceService(root_directory=str(tmp_path), max_file_bytes=1024 * 1024)
    alice_root = ws.get_user_root("u-ws-alice")
    bob_root = ws.get_user_root("u-ws-bob")

    (alice_root / "metrics.csv").write_text("dept,spend\nAI,300\nOps,150\n", encoding="utf-8")
    (bob_root / "bob_secret.txt").write_text("Bob confidential", encoding="utf-8")

    policy = SafetyPolicy(
        allowed_tools=[
            "workspace_files",
            "document_reader",
            "data_analyzer",
            "workspace_report_writer",
        ]
    )
    registry = ToolRegistry(policy)
    registry.register(WorkspaceFilesTool(ws))
    registry.register(DocumentReaderTool(ws))
    registry.register(StructuredDataTool(ws))
    registry.register(WorkspaceReportWriterTool(ws))

    mock_llm = MockLLMProvider(
        plan_steps=[
            {
                "step_id": 1,
                "description": "Summarize metrics.csv",
                "action_type": "tool",
                "tool_name": "data_analyzer",
                "tool_params": {"operation": "summary", "path": "metrics.csv"},
            },
            {
                "step_id": 2,
                "description": "Export report to reports/metrics_summary.md",
                "action_type": "tool",
                "tool_name": "workspace_report_writer",
                "tool_params": {
                    "path": "reports/metrics_summary.md",
                    "content": "# Metrics Summary\nAnalyzed metrics.csv",
                },
            },
        ]
    )
    monkeypatch.setattr(
        "app.services.task_service.get_llm_provider",
        lambda settings=None, model_override=None: mock_llm,
    )

    alice = UserModel(
        id="u-ws-alice",
        email="alice_ws@test.local",
        username="alice_ws",
        password_hash="x",
        role="user",
        is_active=True,
    )
    bob = UserModel(
        id="u-ws-bob",
        email="bob_ws@test.local",
        username="bob_ws",
        password_hash="x",
        role="user",
        is_active=True,
    )
    db_session.add_all([alice, bob])
    db_session.commit()

    active = {"user": alice}
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: active["user"]
    app.dependency_overrides[get_workspace_service] = lambda: ws
    app.dependency_overrides[get_tool_registry] = lambda: registry
    app.dependency_overrides[get_semantic_memory] = lambda: MockSemanticMemory(available=True)

    try:
        client = TestClient(app)

        # 1. Cross-user workspace isolation
        alice_files = client.get("/api/v1/workspace/files").json()
        assert [f["path"] for f in alice_files["files"]] == ["metrics.csv"]

        # Alice cannot traverse to Bob's file
        trav = client.get("/api/v1/workspace/files/content?path=../u-ws-bob/bob_secret.txt")
        assert trav.status_code == 403

        # 2. Multi-step task: step 1 (data_analyzer) executes, step 2 (workspace_report_writer) pauses for approval
        t_resp = client.post(
            "/api/v1/tasks/submit",
            json={"goal": "Analyze metrics.csv and write a summary report", "session_id": "ws-sess"},
        )
        assert t_resp.status_code == 201
        t_data = t_resp.json()
        assert t_data["status"] == "awaiting_approval"
        assert not (alice_root / "reports" / "metrics_summary.md").exists()

        # 3. Alice approves -> report written -> task completes
        pending = client.get("/api/v1/approvals/pending").json()
        assert pending["total"] == 1
        app_id = pending["items"][0]["id"]

        app_res = client.post(f"/api/v1/approvals/{app_id}/approve")
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "executed"
        assert (alice_root / "reports" / "metrics_summary.md").exists()

        final_task = client.get(f"/api/v1/tasks/{t_data['id']}").json()
        assert final_task["status"] == "completed"
    finally:
        app.dependency_overrides.clear()
