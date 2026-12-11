"""ApprovalService: durable human-in-the-loop approvals with hash, expiry, and concurrency guards."""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy import desc, update
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.safety import APPROVAL_REQUIRED_PERMISSIONS, BLOCKED_CAPABILITIES
from app.db.models import ToolApprovalModel, UserModel
from app.services.audit_service import AuditService
from app.tools.base import ToolResult
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)


class ApprovalNotFoundError(Exception):
    """Raised when an approval request is not found."""


class ApprovalAccessDeniedError(Exception):
    """Raised when a user tries to access or act on another user's approval."""


class ApprovalStateError(Exception):
    """Raised on invalid state transition, expiration, tamper detection, or concurrent execution."""


def compute_argument_hash(tool_name: str, arguments: Dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash binding tool_name and canonicalized arguments."""
    canonical = json.dumps(
        {"tool_name": tool_name, "arguments": arguments or {}},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ApprovalService:
    """Manages human-in-the-loop tool approval requests, execution locking, and audit trails."""

    def __init__(self, db: Session, tool_registry: ToolRegistry) -> None:
        self._db = db
        self._tools = tool_registry
        self._audit = AuditService(db)

    def create_approval_request(
        self,
        user_id: str,
        tool_name: str,
        action_description: str,
        arguments: Dict[str, Any],
        task_id: Optional[str] = None,
        session_id: Optional[str] = None,
        step_id: Optional[int] = None,
        expires_minutes: int = 30,
        idempotency_key: Optional[str] = None,
    ) -> ToolApprovalModel:
        if tool_name in BLOCKED_CAPABILITIES:
            self._audit.record_event(
                event_type="approval.denied",
                resource_type="tool_approval",
                action="create",
                outcome="denied",
                actor_user_id=user_id,
                metadata={"tool_name": tool_name, "reason": "blocked_capability"},
            )
            raise ApprovalStateError(f"Capability '{tool_name}' is permanently prohibited.")

        tool = self._tools.get(tool_name)
        if tool is None:
            raise ApprovalStateError(f"Tool '{tool_name}' is not registered or allowlisted.")

        if idempotency_key:
            existing = (
                self._db.query(ToolApprovalModel)
                .filter(ToolApprovalModel.idempotency_key == idempotency_key)
                .first()
            )
            if existing:
                return existing

        now = datetime.now(timezone.utc)
        arg_hash = compute_argument_hash(tool_name, arguments)

        approval = ToolApprovalModel(
            user_id=user_id,
            task_id=task_id,
            session_id=session_id,
            step_id=step_id,
            tool_name=tool_name,
            permission_category=tool.permission,
            action_description=action_description,
            arguments_json=arguments or {},
            argument_hash=arg_hash,
            status="pending",
            idempotency_key=idempotency_key,
            idempotent=bool(tool.idempotent),
            requested_at=now,
            expires_at=now + timedelta(minutes=expires_minutes),
        )
        self._db.add(approval)
        self._db.commit()
        self._db.refresh(approval)

        self._audit.record_event(
            event_type="approval.requested",
            resource_type="tool_approval",
            resource_id=approval.id,
            action="create",
            outcome="success",
            actor_user_id=user_id,
            metadata={
                "tool_name": tool_name,
                "permission": tool.permission,
                "task_id": task_id,
            },
        )
        return approval

    def get_approval(
        self, approval_id: str, user_id: Optional[str] = None
    ) -> ToolApprovalModel:
        row = (
            self._db.query(ToolApprovalModel)
            .filter(ToolApprovalModel.id == approval_id)
            .first()
        )
        if not row:
            raise ApprovalNotFoundError(f"Approval '{approval_id}' not found.")
        if user_id is not None and row.user_id != user_id:
            self._audit.record_event(
                event_type="authorization.denied",
                resource_type="tool_approval",
                resource_id=approval_id,
                action="read",
                outcome="denied",
                actor_user_id=user_id,
            )
            raise ApprovalAccessDeniedError("Access denied to the requested approval.")
        return row

    def list_pending(
        self, user_id: str, limit: int = 25, offset: int = 0
    ) -> Tuple[List[ToolApprovalModel], int]:
        q = self._db.query(ToolApprovalModel).filter(
            ToolApprovalModel.user_id == user_id,
            ToolApprovalModel.status == "pending",
        )
        total = q.count()
        items = (
            q.order_by(desc(ToolApprovalModel.requested_at))
            .offset(offset)
            .limit(limit)
            .all()
        )
        return items, int(total)

    def list_history(
        self, user_id: str, limit: int = 25, offset: int = 0
    ) -> Tuple[List[ToolApprovalModel], int]:
        q = self._db.query(ToolApprovalModel).filter(
            ToolApprovalModel.user_id == user_id
        )
        total = q.count()
        items = (
            q.order_by(desc(ToolApprovalModel.requested_at))
            .offset(offset)
            .limit(limit)
            .all()
        )
        return items, int(total)

    def reject_approval(
        self,
        approval_id: str,
        reviewer: UserModel,
        notes: Optional[str] = None,
    ) -> ToolApprovalModel:
        approval = self.get_approval(approval_id, user_id=reviewer.id)
        if approval.status != "pending":
            raise ApprovalStateError(
                f"Only pending approvals can be rejected (current status: '{approval.status}')."
            )
        approval.status = "rejected"
        approval.reviewer_id = reviewer.id
        approval.reviewed_at = datetime.now(timezone.utc)
        approval.review_notes = notes
        self._db.commit()
        self._db.refresh(approval)

        self._audit.record_event(
            event_type="approval.rejected",
            resource_type="tool_approval",
            resource_id=approval.id,
            action="reject",
            outcome="success",
            actor_user_id=reviewer.id,
            metadata={"tool_name": approval.tool_name, "task_id": approval.task_id},
        )
        return approval

    def cancel_approval(
        self,
        approval_id: str,
        user: UserModel,
    ) -> ToolApprovalModel:
        approval = self.get_approval(approval_id, user_id=user.id)
        if approval.status != "pending":
            raise ApprovalStateError(
                f"Only pending approvals can be cancelled (current status: '{approval.status}')."
            )
        approval.status = "cancelled"
        self._db.commit()
        self._db.refresh(approval)

        self._audit.record_event(
            event_type="approval.cancelled",
            resource_type="tool_approval",
            resource_id=approval.id,
            action="cancel",
            outcome="success",
            actor_user_id=user.id,
            metadata={"tool_name": approval.tool_name},
        )
        return approval

    def approve_and_execute(
        self,
        approval_id: str,
        reviewer: UserModel,
        notes: Optional[str] = None,
        on_executed: Optional[Callable[[ToolApprovalModel, ToolResult], None]] = None,
    ) -> ToolApprovalModel:
        """Revalidate ownership, expiration, tool registration, and argument hash, then execute once."""
        approval = self.get_approval(approval_id, user_id=reviewer.id)

        if approval.status != "pending":
            raise ApprovalStateError(
                f"Approval cannot be executed in status '{approval.status}'."
            )

        now = datetime.now(timezone.utc)
        expires_at = (
            approval.expires_at
            if approval.expires_at.tzinfo
            else approval.expires_at.replace(tzinfo=timezone.utc)
        )
        if now > expires_at:
            approval.status = "expired"
            self._db.commit()
            self._audit.record_event(
                event_type="approval.expired",
                resource_type="tool_approval",
                resource_id=approval.id,
                action="approve",
                outcome="denied",
                actor_user_id=reviewer.id,
            )
            raise ApprovalStateError("Approval request has expired.")

        # Revalidate argument integrity before execution
        recomputed_hash = compute_argument_hash(
            approval.tool_name, approval.arguments_json or {}
        )
        if not hmac.compare_digest(recomputed_hash, approval.argument_hash):
            self._audit.record_event(
                event_type="approval.tamper_detected",
                resource_type="tool_approval",
                resource_id=approval.id,
                action="approve",
                outcome="denied",
                actor_user_id=reviewer.id,
            )
            raise ApprovalStateError(
                "Approval argument hash mismatch; execution blocked."
            )

        # Revalidate tool registration and permission category
        tool = self._tools.get(approval.tool_name)
        if tool is None:
            raise ApprovalStateError(
                f"Tool '{approval.tool_name}' is no longer registered."
            )
        if tool.permission != approval.permission_category and (
            tool.permission in APPROVAL_REQUIRED_PERMISSIONS
        ):
            raise ApprovalStateError("Tool permission category changed since request.")

        # Atomic status transition prevents concurrent duplicate execution
        stmt = (
            update(ToolApprovalModel)
            .where(
                ToolApprovalModel.id == approval.id,
                ToolApprovalModel.status == "pending",
            )
            .values(
                status="executing",
                reviewer_id=reviewer.id,
                reviewed_at=now,
                review_notes=notes,
            )
        )
        res = self._db.execute(stmt)
        self._db.commit()
        if res.rowcount != 1:
            raise ApprovalStateError(
                "Approval was already claimed by a concurrent request."
            )

        self._audit.record_event(
            event_type="approval.approved",
            resource_type="tool_approval",
            resource_id=approval.id,
            action="approve",
            outcome="success",
            actor_user_id=reviewer.id,
            metadata={"tool_name": approval.tool_name, "task_id": approval.task_id},
        )

        return self._execute_locked_approval(approval.id, reviewer.id, on_executed)

    def retry_failed_approval(
        self,
        approval_id: str,
        reviewer: UserModel,
        on_executed: Optional[Callable[[ToolApprovalModel, ToolResult], None]] = None,
    ) -> ToolApprovalModel:
        """Retry a failed approval ONLY if its tool is marked idempotent."""
        approval = self.get_approval(approval_id, user_id=reviewer.id)
        if approval.status != "failed":
            raise ApprovalStateError(
                f"Only failed approvals can be retried (current status: '{approval.status}')."
            )
        if not approval.idempotent:
            raise ApprovalStateError(
                f"Tool '{approval.tool_name}' is not idempotent and cannot be safely retried."
            )

        stmt = (
            update(ToolApprovalModel)
            .where(
                ToolApprovalModel.id == approval.id,
                ToolApprovalModel.status == "failed",
            )
            .values(status="executing", failure_reason=None)
        )
        res = self._db.execute(stmt)
        self._db.commit()
        if res.rowcount != 1:
            raise ApprovalStateError("Approval retry conflict.")

        return self._execute_locked_approval(approval.id, reviewer.id, on_executed)

    def _execute_locked_approval(
        self,
        approval_id: str,
        actor_user_id: str,
        on_executed: Optional[Callable[[ToolApprovalModel, ToolResult], None]],
    ) -> ToolApprovalModel:
        approval = self.get_approval(approval_id)
        self._audit.record_event(
            event_type="tool.execution.started",
            resource_type="tool_approval",
            resource_id=approval.id,
            action="execute",
            outcome="success",
            actor_user_id=actor_user_id,
            metadata={"tool_name": approval.tool_name},
        )

        try:
            tool_res = self._tools.execute_tool(
                tool_name=approval.tool_name,
                params=approval.arguments_json or {},
                approved=True,
                user_id=approval.user_id,
            )
            now = datetime.now(timezone.utc)
            if tool_res.success:
                approval.status = "executed"
                approval.executed_at = now
                approval.execution_result_summary = str(tool_res.output)[:1000]
                approval.failure_reason = None
                self._db.commit()
                self._db.refresh(approval)

                self._audit.record_event(
                    event_type="tool.execution.completed",
                    resource_type="tool_approval",
                    resource_id=approval.id,
                    action="execute",
                    outcome="success",
                    actor_user_id=actor_user_id,
                    metadata={"tool_name": approval.tool_name},
                )
            else:
                approval.status = "failed"
                approval.executed_at = now
                approval.failure_reason = (tool_res.error or "Tool execution failed.")[:1000]
                self._db.commit()
                self._db.refresh(approval)

                self._audit.record_event(
                    event_type="tool.execution.failed",
                    resource_type="tool_approval",
                    resource_id=approval.id,
                    action="execute",
                    outcome="failure",
                    actor_user_id=actor_user_id,
                    metadata={"tool_name": approval.tool_name, "error": approval.failure_reason},
                )

            if on_executed is not None:
                on_executed(approval, tool_res)
            return approval
        except Exception as exc:
            self._db.rollback()
            approval = self.get_approval(approval_id)
            approval.status = "failed"
            approval.failure_reason = str(exc)[:1000]
            self._db.commit()
            self._db.refresh(approval)
            self._audit.record_event(
                event_type="tool.execution.failed",
                resource_type="tool_approval",
                resource_id=approval.id,
                action="execute",
                outcome="failure",
                actor_user_id=actor_user_id,
                metadata={"tool_name": approval.tool_name, "error": str(exc)[:200]},
            )
            return approval
