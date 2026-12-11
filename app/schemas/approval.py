"""Pydantic schemas for human-in-the-loop tool approvals and audit logs."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ApprovalReviewRequest(BaseModel):
    """Optional notes when approving or rejecting a tool approval request."""

    notes: Optional[str] = Field(default=None, max_length=1000)


class ApprovalResponse(BaseModel):
    """Public representation of a tool approval request."""

    id: str
    user_id: str
    task_id: Optional[str] = None
    session_id: Optional[str] = None
    step_id: Optional[int] = None
    tool_name: str
    permission_category: str
    action_description: str
    arguments_json: Dict[str, Any] = Field(default_factory=dict)
    argument_hash: str
    status: str
    idempotent: bool
    requested_at: datetime
    expires_at: datetime
    reviewed_at: Optional[datetime] = None
    reviewer_id: Optional[str] = None
    review_notes: Optional[str] = None
    executed_at: Optional[datetime] = None
    execution_result_summary: Optional[str] = None
    failure_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ApprovalListResponse(BaseModel):
    """Paginated list of tool approvals."""

    total: int
    limit: int
    offset: int
    items: List[ApprovalResponse]


class ApprovalStatusResponse(BaseModel):
    """Lightweight status view for an approval."""

    id: str
    status: str
    tool_name: str
    expires_at: datetime
    executed_at: Optional[datetime] = None


class AuditLogResponse(BaseModel):
    """Public representation of an immutable audit log entry."""

    id: str
    actor_user_id: Optional[str] = None
    event_type: str
    resource_type: str
    resource_id: Optional[str] = None
    action: str
    outcome: str
    correlation_id: Optional[str] = None
    metadata_json: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    model_config = {"from_attributes": True}


class AuditLogListResponse(BaseModel):
    """Paginated list of audit log entries."""

    total: int
    limit: int
    offset: int
    items: List[AuditLogResponse]
