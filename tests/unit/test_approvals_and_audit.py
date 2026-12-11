"""Unit tests for ToolPermission, SafetyPolicy, ApprovalService, and AuditService."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import pytest

from app.core.safety import SafetyPolicy
from app.db.models import AuditLogModel, ToolApprovalModel, UserModel
from app.services.approval_service import (
    ApprovalAccessDeniedError,
    ApprovalService,
    ApprovalStateError,
)
from app.services.audit_service import AuditService, scrub_metadata
from app.tools.base import BaseTool, ToolResult
from app.tools.registry import ToolRegistry


class MockExternalTool(BaseTool):
    name = "mock_webhook"
    description = "Mock external webhook sender"
    permission = "external_write"
    is_external = True
    idempotent = False

    def __init__(self, should_fail: bool = False) -> None:
        self.calls = 0
        self.should_fail = should_fail

    def execute(self, params: Dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.should_fail:
            return ToolResult(tool_name=self.name, success=False, error="Webhook 503")
        return ToolResult(
            tool_name=self.name,
            success=True,
            output={"sent_to": params.get("target")},
        )


def _make_user(db, user_id: str, username: str) -> UserModel:
    u = UserModel(
        id=user_id,
        email=f"{username}@test.local",
        username=username,
        password_hash="not-used",
        role="user",
        is_active=True,
    )
    db.add(u)
    db.commit()
    return u


def test_tool_permission_classification_and_safety_policy():
    policy = SafetyPolicy(allowed_tools=["calculator", "mock_webhook", "internal_note"])

    assert policy.check_tool_execution("calculator", permission="read").allowed is True
    assert policy.check_tool_execution("internal_note", permission="internal_write").allowed is True

    ext = policy.check_tool_execution("mock_webhook", permission="external_write", approved=False)
    assert ext.allowed is False and ext.requires_approval is True

    hi = policy.check_tool_execution("mock_webhook", permission="high_impact", approved=False)
    assert hi.allowed is False and hi.requires_approval is True

    # Unknown tool or unknown permission denied by default
    unk_tool = policy.check_tool_execution("mystery_tool", permission="read")
    assert unk_tool.allowed is False and unk_tool.requires_approval is False

    unk_perm = policy.check_tool_execution("calculator", permission="super_root")
    assert unk_perm.allowed is False and unk_perm.requires_approval is False

    # Forbidden capabilities blocked
    assert policy.check_tool_execution("unrestricted_shell", permission="read").allowed is False
    assert policy.check_tool_execution("arbitrary_python_exec", permission="read").allowed is False
    assert policy.check_tool_execution("self_source_modification", permission="read").allowed is False


def test_approval_lifecycle_hash_tamper_expiry_and_duplicate_prevention(db_session):
    alice = _make_user(db_session, "u-alice", "alice")
    bob = _make_user(db_session, "u-bob", "bob")

    tool = MockExternalTool()
    policy = SafetyPolicy(allowed_tools=["mock_webhook"])
    registry = ToolRegistry(policy)
    registry.register(tool)

    svc = ApprovalService(db_session, registry)

    req = svc.create_approval_request(
        user_id=alice.id,
        tool_name="mock_webhook",
        action_description="Send notification",
        arguments={"target": "https://example.local/hook"},
    )
    assert req.status == "pending"
    assert tool.calls == 0

    # Cross-user access denied
    with pytest.raises(ApprovalAccessDeniedError):
        svc.approve_and_execute(req.id, reviewer=bob)

    # Argument tampering detected and blocked
    req.arguments_json = {"target": "https://evil.local/steal"}
    db_session.commit()
    with pytest.raises(ApprovalStateError, match="hash mismatch"):
        svc.approve_and_execute(req.id, reviewer=alice)

    # Restore valid arguments and approve once
    req.arguments_json = {"target": "https://example.local/hook"}
    db_session.commit()
    executed = svc.approve_and_execute(req.id, reviewer=alice)
    assert executed.status == "executed"
    assert tool.calls == 1

    # Duplicate/replayed approval cannot execute again
    with pytest.raises(ApprovalStateError):
        svc.approve_and_execute(req.id, reviewer=alice)
    assert tool.calls == 1


def test_expired_and_rejected_approvals_cannot_execute(db_session):
    alice = _make_user(db_session, "u-exp", "alice_exp")
    tool = MockExternalTool()
    registry = ToolRegistry(SafetyPolicy(allowed_tools=["mock_webhook"]))
    registry.register(tool)
    svc = ApprovalService(db_session, registry)

    expired_req = svc.create_approval_request(
        user_id=alice.id,
        tool_name="mock_webhook",
        action_description="Expired call",
        arguments={"target": "a"},
    )
    expired_req.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()

    with pytest.raises(ApprovalStateError, match="expired"):
        svc.approve_and_execute(expired_req.id, reviewer=alice)
    assert svc.get_approval(expired_req.id).status == "expired"
    assert tool.calls == 0

    rej_req = svc.create_approval_request(
        user_id=alice.id,
        tool_name="mock_webhook",
        action_description="Rejected call",
        arguments={"target": "b"},
    )
    svc.reject_approval(rej_req.id, reviewer=alice, notes="No")
    with pytest.raises(ApprovalStateError):
        svc.approve_and_execute(rej_req.id, reviewer=alice)
    assert tool.calls == 0


def test_audit_scrubs_secrets_and_records_events(db_session):
    scrubbed = scrub_metadata(
        {
            "tool": "mock_webhook",
            "password": "secret",
            "nested": {"access_token": "jwt123", "ok": True},
        }
    )
    assert scrubbed["password"] == "[REDACTED]"
    assert scrubbed["nested"]["access_token"] == "[REDACTED]"
    assert scrubbed["nested"]["ok"] is True

    audit = AuditService(db_session)
    audit.record_event(
        event_type="auth.login.failed",
        resource_type="user",
        action="login",
        outcome="failure",
        metadata={"api_key": "should-not-leak"},
    )
    rows = db_session.query(AuditLogModel).all()
    assert len(rows) == 1
    assert rows[0].metadata_json["api_key"] == "[REDACTED]"
