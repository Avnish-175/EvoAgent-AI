"""Learning Center API endpoints for proposals, approvals, versions, strategies, and skills."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.api.dependencies import (
    get_job_manager,
    get_learning_service,
    get_scheduled_learning_service,
    require_operator_auth,
)
from app.db.models import ConsolidatedKnowledgeModel
from app.db.session import get_db
from app.learning.job_manager import (
    BackgroundJobManager,
    JobNotFoundError,
    JobStateError,
)
from app.learning.scheduler import ScheduledLearningService
from app.learning.strategy_optimizer import PostgresStrategyOptimizer
from app.schemas.learning import (
    BackgroundJobListResponse,
    BackgroundJobResponse,
    ConsolidatedKnowledgeResponse,
    ConsolidationOverviewResponse,
    LearningVersionResponse,
    ProposalActivateRequest,
    ProposalListResponse,
    ProposalResponse,
    ProposalReviewRequest,
    SchedulerConfigResponse,
    SchedulerConfigUpdateRequest,
    SchedulerStatusResponse,
    StrategyMetricsItem,
    StrategyTrendResponse,
    VersionListResponse,
    VersionRollbackRequest,
)
from app.services.learning_service import (
    LearningNotFoundError,
    LearningService,
    LearningStateError,
    SUPPORTED_ARTIFACT_TYPES,
)

router = APIRouter(prefix="/learning", tags=["Learning"])


@router.get("/overview")
def get_learning_overview(
    service: LearningService = Depends(get_learning_service),
) -> Dict[str, Any]:
    """Return learning metrics, feedback history, versions, and subsystem status."""
    return service.get_overview()


@router.get("/proposals", response_model=ProposalListResponse)
def list_proposals(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    artifact_type: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: LearningService = Depends(get_learning_service),
) -> ProposalListResponse:
    """List learning proposals with optional filtering and pagination."""
    if artifact_type and artifact_type not in SUPPORTED_ARTIFACT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported artifact_type '{artifact_type}'.",
        )
    items, total = service.list_proposals(
        status=status_filter,
        artifact_type=artifact_type,
        limit=limit,
        offset=offset,
    )
    return ProposalListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[ProposalResponse.model_validate(p) for p in items],
    )


@router.get("/proposals/{proposal_id}", response_model=ProposalResponse)
def get_proposal(
    proposal_id: str,
    service: LearningService = Depends(get_learning_service),
) -> ProposalResponse:
    """Retrieve a single learning proposal by ID."""
    try:
        row = service.get_proposal(proposal_id)
        return ProposalResponse.model_validate(row)
    except LearningNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/proposals/{proposal_id}/approve", response_model=ProposalResponse)
def approve_proposal(
    proposal_id: str,
    payload: Optional[ProposalReviewRequest] = None,
    service: LearningService = Depends(get_learning_service),
) -> ProposalResponse:
    """Explicitly approve a pending learning proposal."""
    req = payload or ProposalReviewRequest()
    try:
        row = service.approve_proposal(
            proposal_id=proposal_id,
            reviewed_by=req.reviewed_by,
            notes=req.notes,
        )
        return ProposalResponse.model_validate(row)
    except LearningNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LearningStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/proposals/{proposal_id}/reject", response_model=ProposalResponse)
def reject_proposal(
    proposal_id: str,
    payload: Optional[ProposalReviewRequest] = None,
    service: LearningService = Depends(get_learning_service),
) -> ProposalResponse:
    """Reject a pending or approved learning proposal."""
    req = payload or ProposalReviewRequest()
    try:
        row = service.reject_proposal(
            proposal_id=proposal_id,
            reviewed_by=req.reviewed_by,
            notes=req.notes,
        )
        return ProposalResponse.model_validate(row)
    except LearningNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LearningStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/proposals/{proposal_id}/activate", response_model=Dict[str, Any])
def activate_proposal(
    proposal_id: str,
    payload: Optional[ProposalActivateRequest] = None,
    service: LearningService = Depends(get_learning_service),
) -> Dict[str, Any]:
    """Activate an approved learning proposal into a new LearningVersionModel."""
    req = payload or ProposalActivateRequest()
    try:
        proposal, version = service.activate_proposal(
            proposal_id=proposal_id,
            activated_by=req.activated_by,
        )
        return {
            "proposal": ProposalResponse.model_validate(proposal),
            "version": LearningVersionResponse.model_validate(version),
        }
    except LearningNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LearningStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/versions", response_model=VersionListResponse)
def list_versions(
    artifact_type: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: LearningService = Depends(get_learning_service),
) -> VersionListResponse:
    """List versioned learning artifacts."""
    if artifact_type and artifact_type not in SUPPORTED_ARTIFACT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported artifact_type '{artifact_type}'.",
        )
    items, total = service.list_versions(
        artifact_type=artifact_type, limit=limit, offset=offset
    )
    return VersionListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[LearningVersionResponse.model_validate(v) for v in items],
    )


# ------------------------------------------------------------------------------
# Phase 5: Scheduler, Background Jobs, Consolidation & Strategy Trends
# ------------------------------------------------------------------------------


@router.get("/scheduler/status", response_model=SchedulerStatusResponse)
def get_scheduler_status(
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> SchedulerStatusResponse:
    """Return current scheduler status, checkpoint, and next run time."""
    sched = scheduler.get_or_create_schedule()
    return SchedulerStatusResponse(
        job_key=sched.job_key,
        enabled=sched.enabled,
        is_running=sched.is_running,
        interval_hours=sched.interval_hours,
        batch_size=sched.batch_size,
        lookback_days=sched.lookback_days,
        consolidation_enabled=sched.consolidation_enabled,
        last_run_at=sched.last_run_at,
        last_successful_at=sched.last_successful_at,
        last_checkpoint_at=sched.last_checkpoint_at,
        next_run_at=sched.next_run_at,
    )


@router.get("/scheduler/config", response_model=SchedulerConfigResponse)
def get_scheduler_config(
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> SchedulerConfigResponse:
    """Return persisted scheduler configuration."""
    sched = scheduler.get_or_create_schedule()
    return SchedulerConfigResponse(
        job_key=sched.job_key,
        enabled=sched.enabled,
        interval_hours=sched.interval_hours,
        batch_size=sched.batch_size,
        lookback_days=sched.lookback_days,
        consolidation_enabled=sched.consolidation_enabled,
    )


@router.put("/scheduler/config", response_model=SchedulerConfigResponse)
def update_scheduler_config(
    payload: SchedulerConfigUpdateRequest,
    _auth: str = Depends(require_operator_auth),
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> SchedulerConfigResponse:
    """Update scheduler configuration (requires operator authentication)."""
    sched = scheduler.update_config(
        enabled=payload.enabled,
        interval_hours=payload.interval_hours,
        batch_size=payload.batch_size,
        lookback_days=payload.lookback_days,
        consolidation_enabled=payload.consolidation_enabled,
    )
    return SchedulerConfigResponse(
        job_key=sched.job_key,
        enabled=sched.enabled,
        interval_hours=sched.interval_hours,
        batch_size=sched.batch_size,
        lookback_days=sched.lookback_days,
        consolidation_enabled=sched.consolidation_enabled,
    )


@router.post("/scheduler/trigger")
def trigger_scheduled_learning(
    _auth: str = Depends(require_operator_auth),
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> Dict[str, Any]:
    """Manually trigger a bounded scheduled learning cycle (requires operator auth)."""
    return scheduler.run_scheduled_cycle(trigger_source="manual", force=True)


@router.get("/scheduler/runs", response_model=BackgroundJobListResponse)
def list_scheduler_runs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    job_manager: BackgroundJobManager = Depends(get_job_manager),
) -> BackgroundJobListResponse:
    """List scheduled and manual learning job runs."""
    items, total = job_manager.list_jobs(limit=limit, offset=offset)
    return BackgroundJobListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[BackgroundJobResponse.model_validate(j) for j in items],
    )


@router.get("/jobs", response_model=BackgroundJobListResponse)
def list_background_jobs(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    job_manager: BackgroundJobManager = Depends(get_job_manager),
) -> BackgroundJobListResponse:
    """List background jobs with optional status filter and pagination."""
    items, total = job_manager.list_jobs(
        status=status_filter, limit=limit, offset=offset
    )
    return BackgroundJobListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[BackgroundJobResponse.model_validate(j) for j in items],
    )


@router.get("/jobs/{job_id}", response_model=BackgroundJobResponse)
def get_background_job(
    job_id: str,
    job_manager: BackgroundJobManager = Depends(get_job_manager),
) -> BackgroundJobResponse:
    """Retrieve a single background job by ID."""
    try:
        job = job_manager.get_job(job_id)
        return BackgroundJobResponse.model_validate(job)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/retry")
def retry_background_job(
    job_id: str,
    _auth: str = Depends(require_operator_auth),
    job_manager: BackgroundJobManager = Depends(get_job_manager),
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> Dict[str, Any]:
    """Retry a failed or cancelled job if within max_retries (requires operator auth)."""
    try:
        job = job_manager.prepare_retry(job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except JobStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return scheduler.run_scheduled_cycle(
        trigger_source="retry", existing_job_id=job.id, force=True
    )


@router.get("/consolidation/overview", response_model=ConsolidationOverviewResponse)
def get_consolidation_overview(db: Session = Depends(get_db)) -> ConsolidationOverviewResponse:
    """Return summary counts of consolidated knowledge insights."""
    total = db.query(func.count(ConsolidatedKnowledgeModel.id)).scalar() or 0
    verified = (
        db.query(func.count(ConsolidatedKnowledgeModel.id))
        .filter(ConsolidatedKnowledgeModel.verification_status == "verified")
        .scalar()
        or 0
    )
    contradictory = (
        db.query(func.count(ConsolidatedKnowledgeModel.id))
        .filter(ConsolidatedKnowledgeModel.verification_status == "contradictory")
        .scalar()
        or 0
    )
    low_conf = (
        db.query(func.count(ConsolidatedKnowledgeModel.id))
        .filter(ConsolidatedKnowledgeModel.verification_status == "low_confidence")
        .scalar()
        or 0
    )
    return ConsolidationOverviewResponse(
        total_insights=int(total),
        verified_insights=int(verified),
        contradictory_insights=int(contradictory),
        low_confidence_insights=int(low_conf),
    )


@router.get("/consolidation/insights", response_model=List[ConsolidatedKnowledgeResponse])
def list_consolidated_insights(
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> List[ConsolidatedKnowledgeResponse]:
    """List recent consolidated semantic insights with provenance."""
    rows = (
        db.query(ConsolidatedKnowledgeModel)
        .order_by(desc(ConsolidatedKnowledgeModel.updated_at))
        .limit(limit)
        .all()
    )
    return [ConsolidatedKnowledgeResponse.model_validate(r) for r in rows]


@router.get("/strategies/trends", response_model=List[StrategyTrendResponse])
def get_strategy_trends(
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> List[StrategyTrendResponse]:
    """Return historical strategy performance snapshots."""
    rows = PostgresStrategyOptimizer(db).get_strategy_trends(limit=limit)
    return [StrategyTrendResponse.model_validate(r) for r in rows]


@router.get("/versions/{version_id}", response_model=LearningVersionResponse)
def get_version(
    version_id: str,
    service: LearningService = Depends(get_learning_service),
) -> LearningVersionResponse:
    """Retrieve a single learning version by ID."""
    try:
        row = service.get_version(version_id)
        return LearningVersionResponse.model_validate(row)
    except LearningNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/versions/{version_id}/rollback", response_model=LearningVersionResponse)
def rollback_version(
    version_id: str,
    payload: Optional[VersionRollbackRequest] = None,
    service: LearningService = Depends(get_learning_service),
) -> LearningVersionResponse:
    """Rollback a learning version and restore its parent/target version."""
    req = payload or VersionRollbackRequest()
    try:
        restored = service.rollback_version(
            version_id=version_id,
            reason=req.reason,
            target_version_id=req.target_version_id,
        )
        return LearningVersionResponse.model_validate(restored)
    except LearningNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/strategies", response_model=List[StrategyMetricsItem])
def get_strategies(
    service: LearningService = Depends(get_learning_service),
) -> List[StrategyMetricsItem]:
    """Return observed planning strategy performance metrics and recommendations."""
    return service.get_strategy_metrics()


@router.get("/skills", response_model=VersionListResponse)
def get_skills(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: LearningService = Depends(get_learning_service),
) -> VersionListResponse:
    """List versioned skill artifacts."""
    items, total = service.list_versions(
        artifact_type="skill", limit=limit, offset=offset
    )
    return VersionListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[LearningVersionResponse.model_validate(v) for v in items],
    )


# ------------------------------------------------------------------------------
# Phase 5: Scheduler, Background Jobs, Consolidation & Strategy Trends
# ------------------------------------------------------------------------------


@router.get("/scheduler/status", response_model=SchedulerStatusResponse)
def get_scheduler_status(
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> SchedulerStatusResponse:
    """Return current scheduler status, checkpoint, and next run time."""
    sched = scheduler.get_or_create_schedule()
    return SchedulerStatusResponse(
        job_key=sched.job_key,
        enabled=sched.enabled,
        is_running=sched.is_running,
        interval_hours=sched.interval_hours,
        batch_size=sched.batch_size,
        lookback_days=sched.lookback_days,
        consolidation_enabled=sched.consolidation_enabled,
        last_run_at=sched.last_run_at,
        last_successful_at=sched.last_successful_at,
        last_checkpoint_at=sched.last_checkpoint_at,
        next_run_at=sched.next_run_at,
    )


@router.get("/scheduler/config", response_model=SchedulerConfigResponse)
def get_scheduler_config(
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> SchedulerConfigResponse:
    """Return persisted scheduler configuration."""
    sched = scheduler.get_or_create_schedule()
    return SchedulerConfigResponse(
        job_key=sched.job_key,
        enabled=sched.enabled,
        interval_hours=sched.interval_hours,
        batch_size=sched.batch_size,
        lookback_days=sched.lookback_days,
        consolidation_enabled=sched.consolidation_enabled,
    )


@router.put("/scheduler/config", response_model=SchedulerConfigResponse)
def update_scheduler_config(
    payload: SchedulerConfigUpdateRequest,
    _auth: str = Depends(require_operator_auth),
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> SchedulerConfigResponse:
    """Update scheduler configuration (requires operator authentication)."""
    sched = scheduler.update_config(
        enabled=payload.enabled,
        interval_hours=payload.interval_hours,
        batch_size=payload.batch_size,
        lookback_days=payload.lookback_days,
        consolidation_enabled=payload.consolidation_enabled,
    )
    return SchedulerConfigResponse(
        job_key=sched.job_key,
        enabled=sched.enabled,
        interval_hours=sched.interval_hours,
        batch_size=sched.batch_size,
        lookback_days=sched.lookback_days,
        consolidation_enabled=sched.consolidation_enabled,
    )


@router.post("/scheduler/trigger")
def trigger_scheduled_learning(
    _auth: str = Depends(require_operator_auth),
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> Dict[str, Any]:
    """Manually trigger a bounded scheduled learning cycle (requires operator auth)."""
    return scheduler.run_scheduled_cycle(trigger_source="manual", force=True)


@router.get("/scheduler/runs", response_model=BackgroundJobListResponse)
def list_scheduler_runs(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    job_manager: BackgroundJobManager = Depends(get_job_manager),
) -> BackgroundJobListResponse:
    """List scheduled and manual learning job runs."""
    items, total = job_manager.list_jobs(limit=limit, offset=offset)
    return BackgroundJobListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[BackgroundJobResponse.model_validate(j) for j in items],
    )


@router.get("/jobs", response_model=BackgroundJobListResponse)
def list_background_jobs(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    job_manager: BackgroundJobManager = Depends(get_job_manager),
) -> BackgroundJobListResponse:
    """List background jobs with optional status filter and pagination."""
    items, total = job_manager.list_jobs(
        status=status_filter, limit=limit, offset=offset
    )
    return BackgroundJobListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[BackgroundJobResponse.model_validate(j) for j in items],
    )


@router.get("/jobs/{job_id}", response_model=BackgroundJobResponse)
def get_background_job(
    job_id: str,
    job_manager: BackgroundJobManager = Depends(get_job_manager),
) -> BackgroundJobResponse:
    """Retrieve a single background job by ID."""
    try:
        job = job_manager.get_job(job_id)
        return BackgroundJobResponse.model_validate(job)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/jobs/{job_id}/retry")
def retry_background_job(
    job_id: str,
    _auth: str = Depends(require_operator_auth),
    job_manager: BackgroundJobManager = Depends(get_job_manager),
    scheduler: ScheduledLearningService = Depends(get_scheduled_learning_service),
) -> Dict[str, Any]:
    """Retry a failed or cancelled job if within max_retries (requires operator auth)."""
    try:
        job = job_manager.prepare_retry(job_id)
    except JobNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except JobStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return scheduler.run_scheduled_cycle(
        trigger_source="retry", existing_job_id=job.id, force=True
    )


@router.get("/consolidation/overview", response_model=ConsolidationOverviewResponse)
def get_consolidation_overview(db: Session = Depends(get_db)) -> ConsolidationOverviewResponse:
    """Return summary counts of consolidated knowledge insights."""
    total = db.query(func.count(ConsolidatedKnowledgeModel.id)).scalar() or 0
    verified = (
        db.query(func.count(ConsolidatedKnowledgeModel.id))
        .filter(ConsolidatedKnowledgeModel.verification_status == "verified")
        .scalar()
        or 0
    )
    contradictory = (
        db.query(func.count(ConsolidatedKnowledgeModel.id))
        .filter(ConsolidatedKnowledgeModel.verification_status == "contradictory")
        .scalar()
        or 0
    )
    low_conf = (
        db.query(func.count(ConsolidatedKnowledgeModel.id))
        .filter(ConsolidatedKnowledgeModel.verification_status == "low_confidence")
        .scalar()
        or 0
    )
    return ConsolidationOverviewResponse(
        total_insights=int(total),
        verified_insights=int(verified),
        contradictory_insights=int(contradictory),
        low_confidence_insights=int(low_conf),
    )


@router.get("/consolidation/insights", response_model=List[ConsolidatedKnowledgeResponse])
def list_consolidated_insights(
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> List[ConsolidatedKnowledgeResponse]:
    """List recent consolidated semantic insights with provenance."""
    rows = (
        db.query(ConsolidatedKnowledgeModel)
        .order_by(desc(ConsolidatedKnowledgeModel.updated_at))
        .limit(limit)
        .all()
    )
    return [ConsolidatedKnowledgeResponse.model_validate(r) for r in rows]


@router.get("/strategies/trends", response_model=List[StrategyTrendResponse])
def get_strategy_trends(
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> List[StrategyTrendResponse]:
    """Return historical strategy performance snapshots."""
    rows = PostgresStrategyOptimizer(db).get_strategy_trends(limit=limit)
    return [StrategyTrendResponse.model_validate(r) for r in rows]
