"""Authenticated, user-scoped endpoints for controlled read-only web research."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_current_user, get_research_service
from app.db.models import UserModel
from app.schemas.research import (
    ResearchHistoryItem,
    ResearchResponse,
    ResearchSearchRequest,
    ResearchSource,
)
from app.services.research_service import ResearchNotFoundError, ResearchService

router = APIRouter(prefix="/research", tags=["research"])


@router.post("/search", response_model=ResearchResponse)
def search_research(
    payload: ResearchSearchRequest,
    current_user: UserModel = Depends(get_current_user),
    research_service: ResearchService = Depends(get_research_service),
) -> ResearchResponse:
    """Execute a controlled, read-only web research query with provenance."""
    return research_service.run_research(
        user_id=current_user.id,
        query=payload.query,
        max_results=payload.max_results,
        fetch_pages=payload.fetch_pages,
    )


@router.get("/history", response_model=List[ResearchHistoryItem])
def list_research_history(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_user),
    research_service: ResearchService = Depends(get_research_service),
) -> List[ResearchHistoryItem]:
    """List past research runs owned by the authenticated user."""
    records = research_service.list_history(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return [
        ResearchHistoryItem(
            id=rec.id,
            query=rec.query,
            provider=rec.provider,
            status=rec.status,
            source_count=len(rec.sources_json or []),
            created_at=rec.created_at,
        )
        for rec in records
    ]


@router.get("/{research_id}", response_model=ResearchResponse)
def get_research_record(
    research_id: str,
    current_user: UserModel = Depends(get_current_user),
    research_service: ResearchService = Depends(get_research_service),
) -> ResearchResponse:
    """Retrieve a single research record with full sources and provenance."""
    try:
        rec = research_service.get_record(research_id=research_id, user_id=current_user.id)
    except ResearchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    sources = [ResearchSource.model_validate(item) for item in (rec.sources_json or [])]
    return ResearchResponse(
        id=rec.id,
        query=rec.query,
        provider=rec.provider,
        status=rec.status,
        sources=sources,
        summary=rec.summary,
        conflicts=list(rec.conflicts_json or []),
        evidence_sufficient=bool(rec.evidence_sufficient),
        error_message=rec.error_message,
        created_at=rec.created_at,
    )
