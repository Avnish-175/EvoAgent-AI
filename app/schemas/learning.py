"""Pydantic schemas for Phase 3 learning proposals, versions, strategies, and skills."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ProposalResponse(BaseModel):
    """Public representation of a learning proposal."""

    id: str
    artifact_type: str
    artifact_key: str
    title: str
    description: str
    proposed_version: int
    parent_version_id: Optional[str] = None
    status: str
    confidence_score: float
    evidence_count: int
    supporting_episode_ids: List[str] = Field(default_factory=list)
    evidence_summary_json: Dict[str, Any] = Field(default_factory=dict)
    payload_json: Dict[str, Any] = Field(default_factory=dict)
    source_task_id: Optional[str] = None
    source_feedback_id: Optional[str] = None
    reviewed_by: Optional[str] = None
    review_notes: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    activated_at: Optional[datetime] = None
    rollback_reason: Optional[str] = None
    learning_version_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProposalListResponse(BaseModel):
    """Paginated list of learning proposals."""

    total: int
    limit: int
    offset: int
    items: List[ProposalResponse]


class ProposalReviewRequest(BaseModel):
    """Request payload for approving or rejecting a learning proposal."""

    reviewed_by: str = Field(default="operator", min_length=1, max_length=128)
    notes: Optional[str] = Field(default=None, max_length=1000)


class ProposalActivateRequest(BaseModel):
    """Request payload for activating an approved learning proposal."""

    activated_by: str = Field(default="operator", min_length=1, max_length=128)


class LearningVersionResponse(BaseModel):
    """Public representation of a versioned learning artifact."""

    id: str
    artifact_type: str
    artifact_key: str
    version: int
    parent_version_id: Optional[str] = None
    proposal_id: Optional[str] = None
    payload_json: Dict[str, Any] = Field(default_factory=dict)
    confidence_score: Optional[float] = None
    is_active: bool
    status: str
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    activated_at: Optional[datetime] = None
    rollback_reason: Optional[str] = None
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class VersionListResponse(BaseModel):
    """Paginated list of learning versions."""

    total: int
    limit: int
    offset: int
    items: List[LearningVersionResponse]


class VersionRollbackRequest(BaseModel):
    """Request payload for rolling back a learning version."""

    reason: str = Field(default="Manual rollback", min_length=1, max_length=500)
    target_version_id: Optional[str] = None


class StrategyMetricsItem(BaseModel):
    """Aggregated performance metrics for a planning strategy."""

    strategy_key: str
    total_uses: int
    successful_uses: int
    failed_uses: int
    success_rate: float
    avg_confidence: float
    active_version: Optional[int] = None
    recommendation: Optional[str] = None


class SchedulerConfigResponse(BaseModel):
    """Persisted scheduled learning configuration."""

    job_key: str
    enabled: bool
    interval_hours: int
    batch_size: int
    lookback_days: int
    consolidation_enabled: bool


class SchedulerConfigUpdateRequest(BaseModel):
    """Request to update scheduler configuration."""

    enabled: Optional[bool] = None
    interval_hours: Optional[int] = Field(default=None, ge=1, le=168)
    batch_size: Optional[int] = Field(default=None, ge=1, le=100)
    lookback_days: Optional[int] = Field(default=None, ge=1, le=90)
    consolidation_enabled: Optional[bool] = None


class SchedulerStatusResponse(BaseModel):
    """Current scheduler runtime and checkpoint status."""

    job_key: str
    enabled: bool
    is_running: bool
    interval_hours: int
    batch_size: int
    lookback_days: int
    consolidation_enabled: bool
    last_run_at: Optional[datetime] = None
    last_successful_at: Optional[datetime] = None
    last_checkpoint_at: Optional[datetime] = None
    next_run_at: Optional[datetime] = None


class BackgroundJobResponse(BaseModel):
    """Public representation of a background learning job."""

    id: str
    job_type: str
    scheduled_job_id: Optional[str] = None
    trigger_source: str
    status: str
    attempt_count: int
    max_retries: int
    next_retry_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    error_summary: Optional[str] = None
    result_summary_json: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class BackgroundJobListResponse(BaseModel):
    """Paginated background job list."""

    total: int
    limit: int
    offset: int
    items: List[BackgroundJobResponse]


class ConsolidatedKnowledgeResponse(BaseModel):
    """Public representation of a consolidated knowledge insight."""

    id: str
    knowledge_key: str
    knowledge_type: str
    source_type: str
    insight_text: str
    supporting_episode_ids: List[str] = Field(default_factory=list)
    evidence_count: int
    confidence_score: float
    verification_status: str
    contradiction_notes: Optional[str] = None
    chroma_document_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ConsolidationOverviewResponse(BaseModel):
    """Summary counts for consolidated knowledge."""

    total_insights: int
    verified_insights: int
    contradictory_insights: int
    low_confidence_insights: int


class StrategyTrendResponse(BaseModel):
    """Historical strategy performance snapshot."""

    id: str
    strategy_key: str
    active_version: Optional[int] = None
    total_uses: int
    successful_uses: int
    failed_uses: int
    success_rate: float
    avg_confidence: float
    trend_direction: str
    degradation_detected: bool
    window_days: int
    snapshot_at: datetime

    model_config = {"from_attributes": True}
