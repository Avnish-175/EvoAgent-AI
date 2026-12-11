"""Learning Center API endpoints for proposals, approvals, versions, strategies, and skills."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_learning_service
from app.schemas.learning import (
    LearningVersionResponse,
    ProposalActivateRequest,
    ProposalListResponse,
    ProposalResponse,
    ProposalReviewRequest,
    StrategyMetricsItem,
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
