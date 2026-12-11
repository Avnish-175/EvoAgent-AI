"""Base models and versioned/reversible contracts for the learning architecture."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uuid

from pydantic import BaseModel, Field


class LearningArtifactVersion(BaseModel):
    """Versioned, reversible learning update record."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    artifact_type: str  # skill | strategy | procedural_rule
    artifact_key: str
    version: int = 1
    parent_version_id: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    confidence_score: Optional[float] = None
    is_active: bool = True
    rollback_reason: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
