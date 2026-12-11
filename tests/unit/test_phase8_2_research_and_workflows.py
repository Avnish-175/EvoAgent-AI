"""Unit tests for Phase 8.2 controlled web research, DAG orchestration, and workflows."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.agent.executor import TaskExecutor
from app.agent.planner import TaskPlanner
from app.agent.state import PlanStep
from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import UserModel
from app.services.research_service import (
    BaseSearchProvider,
    ResearchSecurityError,
    ResearchService,
    clean_untrusted_web_text,
    validate_safe_public_url,
)
from app.services.workflow_service import (
    WorkflowAccessDeniedError,
    WorkflowService,
)
from app.tools.base import BaseTool, ToolResult
from app.tools.calculator import CalculatorTool
from app.tools.registry import ToolRegistry
from app.tools.research_tool import WebResearchTool
from app.workflows.workflow_schema import (
    WorkflowCreateRequest,
    WorkflowDefinitionSchema,
    WorkflowStepSchema,
    WorkflowUpdateRequest,
    WorkflowValidationError,
    topological_sort_steps,
    validate_workflow_definition,
)
from tests.conftest import MockLLMProvider


class _StubSearchProvider(BaseSearchProvider):
    @property
    def provider_name(self) -> str:
        return "stub_search"

    def search(self, query: str, max_results: int):
        now = datetime.now(timezone.utc).isoformat()
        return [
            {
                "title": "Result A",
                "url": "https://example.com/a",
                "snippet": "Python 3.12 supports faster execution.",
                "retrieved_at": now,
                "relevance_score": 0.9,
            },
            {
                "title": "Result A Duplicate",
                "url": "https://example.com/a",
                "snippet": "Duplicate URL should be deduplicated.",
                "retrieved_at": now,
                "relevance_score": 0.8,
            },
            {
                "title": "Localhost Unsafe",
                "url": "http://127.0.0.1:8000/secret",
                "snippet": "Should be filtered or blocked on fetch.",
                "retrieved_at": now,
                "relevance_score": 0.5,
            },
        ][:max_results]


class _WriteApprovalTool(BaseTool):
    name = "workspace_write"
    description = "Test internal_write tool requiring approval."
    permission = "internal_write"
    requires_explicit_approval = True
    supported_operations = ["write"]

    def execute(self, params, user_id=None):
        return ToolResult(
            tool_name=self.name,
            tool_version=self.version,
            permission=self.permission,
            success=True,
            output={"written": True, "params": params},
        )


class _ExternalTool(BaseTool):
    @property
    def name(self) -> str:
        return "external_api"

    @property
    def description(self) -> str:
        return "External write tool (disallowed in Phase 8.2 workflows)."

    @property
    def permission(self) -> str:
        return "external_write"

    def execute(self, params, user_id=None):
        return ToolResult(success=True, output={})


def _create_user(db_session, email: str, username: str) -> UserModel:
    user = UserModel(
        email=email,
        username=username,
        password_hash="hashed",
        role="user",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def test_validate_safe_public_url_blocks_private_and_non_http():
    for unsafe_url in (
        "http://localhost:8000/api",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "file:///etc/passwd",
        "ftp://example.com/file",
    ):
        with pytest.raises(ResearchSecurityError):
            validate_safe_public_url(unsafe_url)

    with patch("app.services.research_service.socket.getaddrinfo") as mock_dns:
        mock_dns.return_value = [(2, 1, 6, "", ("93.184.216.34", 0))]
        assert validate_safe_public_url("https://example.com/docs") == "https://example.com/docs"


def test_clean_untrusted_web_text_strips_scripts_and_tags():
    raw = "<html><script>alert(1)</script><p>Hello <b>World</b></p></html>"
    cleaned = clean_untrusted_web_text(raw, max_chars=200)
    assert "alert(1)" not in cleaned
    assert "<script>" not in cleaned
    assert "Hello World" in cleaned


def test_research_service_unconfigured_provider(db_session):
    user = _create_user(db_session, "r1@example.com", "r1")
    settings = Settings(research_provider="none")
    svc = ResearchService(db=db_session, settings=settings)

    res = svc.run_research(user_id=user.id, query="FastAPI best practices")
    assert res.status == "unavailable"
    assert res.provider == "none"
    assert res.sources == []
    assert "no search provider is configured" in (res.error_message or "").lower()


def test_research_service_deduplicates_and_scopes_to_user(db_session):
    user_a = _create_user(db_session, "ra@example.com", "ra")
    user_b = _create_user(db_session, "rb@example.com", "rb")
    settings = Settings(research_provider="http_json", research_max_sources=5)
    svc = ResearchService(db=db_session, settings=settings, provider=_StubSearchProvider())

    res = svc.run_research(user_id=user_a.id, query="Python 3.12")
    assert res.status == "completed"
    urls = [s.url for s in res.sources]
    assert urls.count("https://example.com/a") == 1
    assert len(svc.list_history(user_a.id)) == 1
    assert len(svc.list_history(user_b.id)) == 0


def test_web_research_tool_is_read_only_and_rejects_bad_operation(db_session):
    settings = Settings(research_provider="none")
    tool = WebResearchTool(settings=settings)
    assert tool.permission == "read"

    missing_user = tool.execute({"operation": "search", "query": "test"})
    assert missing_user.success is False
    assert "user_id" in (missing_user.error or "")

    bad = tool.execute({"operation": "post_comment", "query": "test"}, user_id="test-user")
    assert bad.success is False
    assert "Invalid web_research input" in (bad.error or "")


def test_workflow_validation_rejects_cycles_and_external_write():
    registry = ToolRegistry(
        safety_policy=SafetyPolicy(allowed_tools=["calculator", "external_api"]),
    )
    registry.register(CalculatorTool())
    registry.register(_ExternalTool())

    cyclic_def = WorkflowDefinitionSchema(
        steps=[
            WorkflowStepSchema(step_id=1, name="A", tool_name="calculator", params={"expression": "1+1"}, depends_on=[2]),
            WorkflowStepSchema(step_id=2, name="B", tool_name="calculator", params={"expression": "2+2"}, depends_on=[1]),
        ]
    )
    with pytest.raises(WorkflowValidationError, match="Circular"):
        validate_workflow_definition(cyclic_def, registry)

    ext_def = WorkflowDefinitionSchema(
        steps=[
            WorkflowStepSchema(step_id=1, name="Ext", tool_name="external_api", params={}),
        ]
    )
    with pytest.raises(WorkflowValidationError, match="prohibited"):
        validate_workflow_definition(ext_def, registry)


def test_workflow_service_lifecycle_versioning_rollback_and_isolation(db_session):
    user_a = _create_user(db_session, "wa@example.com", "wa")
    user_b = _create_user(db_session, "wb@example.com", "wb")

    registry = ToolRegistry(
        safety_policy=SafetyPolicy(allowed_tools=["calculator"]),
    )
    registry.register(CalculatorTool())
    svc = WorkflowService(db=db_session, tool_registry=registry, settings=Settings())

    wf, v1 = svc.create_workflow(
        user_id=user_a.id,
        payload=WorkflowCreateRequest(
            name="Math Pipeline",
            description="Two-step calculation",
            definition=WorkflowDefinitionSchema(
                steps=[
                    WorkflowStepSchema(step_id=1, name="Add", tool_name="calculator", params={"expression": "2 + 3"}),
                    WorkflowStepSchema(
                        step_id=2,
                        name="Multiply",
                        tool_name="calculator",
                        params={"expression": "10 * 5"},
                        depends_on=[1],
                    ),
                ],
                output_mapping={"final": "{{step_2.output}}"},
            ),
        ),
    )
    assert wf.current_version == 1
    assert v1.is_active is True

    # Cross-user access denied
    with pytest.raises(WorkflowAccessDeniedError):
        svc.get_workflow(wf.id, user_b.id)

    # Execute v1
    execution = svc.execute_workflow(wf.id, user_a.id, inputs={})
    assert execution.status == "completed"
    assert str(execution.outputs_json["final"]) == "50"

    # Update to v2
    wf_v2, v2 = svc.update_workflow(
        wf.id,
        user_a.id,
        WorkflowUpdateRequest(
            definition=WorkflowDefinitionSchema(
                steps=[
                    WorkflowStepSchema(step_id=1, name="Add", tool_name="calculator", params={"expression": "7 + 3"}),
                ],
                output_mapping={"final": "{{step_1.output}}"},
            )
        ),
    )
    assert wf_v2.current_version == 2
    assert v2.version == 2

    # Rollback to v1
    wf_rb, rb_ver = svc.rollback_workflow(wf.id, user_a.id, target_version=1, reason="Revert to two-step")
    assert wf_rb.current_version == 3
    assert len(rb_ver.definition_json["steps"]) == 2


def test_workflow_engine_pauses_for_hitl_approval(db_session):
    user = _create_user(db_session, "hitl@example.com", "hitl")
    registry = ToolRegistry(
        safety_policy=SafetyPolicy(allowed_tools=["workspace_write"]),
    )
    registry.register(_WriteApprovalTool())
    svc = WorkflowService(db=db_session, tool_registry=registry, settings=Settings())

    wf, _ = svc.create_workflow(
        user_id=user.id,
        payload=WorkflowCreateRequest(
            name="Write Report",
            description="Requires HITL approval",
            definition=WorkflowDefinitionSchema(
                steps=[
                    WorkflowStepSchema(
                        step_id=1,
                        name="Write",
                        tool_name="workspace_write",
                        operation="write",
                        params={"path": "report.txt"},
                    )
                ]
            ),
        ),
    )
    execution = svc.execute_workflow(wf.id, user.id, inputs={})
    assert execution.status == "awaiting_approval"
    assert execution.step_results_json[0]["approval_id"] is not None


def test_executor_short_circuits_failed_required_dependency():
    registry = ToolRegistry(
        safety_policy=SafetyPolicy(allowed_tools=["calculator"]),
    )
    registry.register(CalculatorTool())
    executor = TaskExecutor(tool_registry=registry, llm=MockLLMProvider(), max_tool_calls=5, max_retries=1)

    steps = [
        PlanStep(
            step_id=1,
            description="Invalid math expression",
            action_type="tool",
            tool_name="calculator",
            tool_params={"expression": "1 / 0"},
            depends_on=[],
            required=True,
        ),
        PlanStep(
            step_id=2,
            description="Dependent step",
            action_type="tool",
            tool_name="calculator",
            tool_params={"expression": "2 + 2"},
            depends_on=[1],
            required=True,
        ),
    ]
    records = executor.execute_plan(goal="Test dependency failure", plan=steps, user_id="u1")
    assert records[0].success is False
    assert records[1].success is False
    assert records[1].skipped is True
    assert "failed dependency" in (records[1].error or "").lower()


def test_planner_rejects_cyclic_plan_and_falls_back():
    registry = ToolRegistry(
        safety_policy=SafetyPolicy(allowed_tools=["calculator"]),
    )
    registry.register(CalculatorTool())
    cyclic_llm = MockLLMProvider(
        plan_steps=[
            {
                "step_id": 1,
                "description": "Step 1",
                "action_type": "tool",
                "tool_name": "calculator",
                "tool_params": {"expression": "1+1"},
                "depends_on": [2],
            },
            {
                "step_id": 2,
                "description": "Step 2",
                "action_type": "tool",
                "tool_name": "calculator",
                "tool_params": {"expression": "2+2"},
                "depends_on": [1],
            },
        ]
    )
    planner = TaskPlanner(llm=cyclic_llm, max_steps=4)
    plan = planner.create_plan(
        goal="Compute 1+1 and 2+2",
        available_tools=registry.describe_tools(),
        conversation_context=[],
    )
    # Planner should detect cycle and fall back to safe valid single-step plan
    assert len(plan) == 1
    assert plan[0].depends_on == []
