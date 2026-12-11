"""User feedback schemas."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class FeedbackCreateRequest(BaseModel):
    """Request payload for submitting user feedback on a task."""

    rating: int = Field(..., ge=1, le=5)
    is_helpful: Optional[bool] = None
    comment: Optional[str] = Field(default=None, max_length=2000)
    correction: Optional[str] = Field(default=None, max_length=2000)


class FeedbackResponse(BaseModel):
    """Persisted feedback response."""

    id: str
    task_id: str
    rating: int
    is_helpful: Optional[bool] = None
    comment: Optional[str] = None
    correction: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}
