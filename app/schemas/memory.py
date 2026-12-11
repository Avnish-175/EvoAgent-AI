"""Pydantic request and response schemas for Episodic, Procedural, and Semantic Memory APIs."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class EpisodeResponse(BaseModel):
    """Public representation of a stored episodic memory."""

    id: str
    task_id: str
    session_id: str
    goal: str
    plan_summary: str
    outcome: str
    final_response_summary: Optional[str] = None
    evaluation_json: Optional[Dict[str, Any]] = None
    reflection_json: Optional[Dict[str, Any]] = None
    feedback_summary: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class EpisodeListResponse(BaseModel):
    """Paginated episodic memory list."""

    total: int
    limit: int
    offset: int
    items: List[EpisodeResponse]


class ProcedureCreateRequest(BaseModel):
    """Request to register a new declarative procedure or version."""

    procedure_key: str = Field(..., min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-]+$")
    description: str = Field(..., min_length=1, max_length=2000)
    steps_template: List[str] = Field(..., min_length=1, max_length=20)
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    is_active: bool = True
    is_approved: bool = True


class ProcedureActivateRequest(BaseModel):
    """Request to activate or deactivate a procedure version."""

    is_active: bool = True
    version: Optional[int] = Field(default=None, ge=1)


class ProcedureRollbackRequest(BaseModel):
    """Request to rollback a procedure to an earlier version."""

    target_version: Optional[int] = Field(default=None, ge=1)
    reason: str = Field(default="Manual rollback", min_length=1, max_length=500)


class ProcedureResponse(BaseModel):
    """Public representation of a versioned procedural memory."""

    id: str
    procedure_key: str
    version: int
    description: str
    steps_template: List[str]
    success_rate: float
    usage_count: int
    success_count: int
    confidence_score: float
    is_active: bool
    is_approved: bool
    parent_version_id: Optional[str] = None
    rollback_reason: Optional[str] = None
    created_at: Optional[datetime] = None
