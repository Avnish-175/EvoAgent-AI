"""Task, execution log, and session schemas."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class TaskCreateRequest(BaseModel):
    """Request to create a task without immediately executing it."""

    goal: str = Field(..., min_length=1, max_length=4000)
    session_id: Optional[str] = Field(default=None, max_length=36)


class TaskSubmitRequest(BaseModel):
    """Options when submitting an existing task (or creating+submitting) to the agent."""

    model_override: Optional[str] = Field(default=None, max_length=128)
    approved_external_tools: bool = Field(default=False)


class TaskCreateAndSubmitRequest(TaskCreateRequest, TaskSubmitRequest):
    """Convenience schema for creating and immediately submitting a task."""


class ExecutionLogResponse(BaseModel):
    """Single execution log entry."""

    id: str
    task_id: str
    step_index: int
    phase: str
    status: str
    summary: str
    details_json: Optional[Dict[str, Any]] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class TaskResponse(BaseModel):
    """Full task status and result representation."""

    id: str
    session_id: str
    goal: str
    status: str
    plan_json: Optional[List[Dict[str, Any]]] = None
    final_response: Optional[str] = None
    evaluation_json: Optional[Dict[str, Any]] = None
    reflection_json: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    model_used: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class TaskHistoryResponse(BaseModel):
    """Task details paired with its preserved execution logs."""

    task: TaskResponse
    execution_logs: List[ExecutionLogResponse]


class ConversationMessageResponse(BaseModel):
    """Session conversation message."""

    id: str
    session_id: str
    role: str
    content: str
    task_id: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}
