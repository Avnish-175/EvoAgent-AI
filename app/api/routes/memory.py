"""Memory API endpoints for Working, Episodic, Semantic, and Procedural memory."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import (
    get_episodic_memory,
    get_procedural_memory,
    get_semantic_memory,
    get_working_memory,
)
from app.memory.base import MemoryQuery
from app.memory.episodic import PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory, ProcedureTemplate
from app.memory.semantic import SemanticMemoryStore
from app.memory.working import WorkingMemory
from app.schemas.memory import (
    EpisodeListResponse,
    EpisodeResponse,
    ProcedureActivateRequest,
    ProcedureCreateRequest,
    ProcedureResponse,
    ProcedureRollbackRequest,
)

router = APIRouter(prefix="/memory", tags=["Memory"])


@router.get("/overview")
def get_memory_overview(
    session_id: Optional[str] = Query(default=None),
    working_memory: WorkingMemory = Depends(get_working_memory),
    semantic_memory: SemanticMemoryStore = Depends(get_semantic_memory),
    episodic_memory: PostgresEpisodicMemory = Depends(get_episodic_memory),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> Dict[str, Any]:
    """Return status and summaries for all four memory subsystems."""
    working_stats = working_memory.get_stats(session_id=session_id)
    recent_working = working_memory.retrieve(
        MemoryQuery(query_text="", session_id=session_id, top_k=10)
    )
    semantic_stats = semantic_memory.get_stats()
    episodic_stats = episodic_memory.get_stats(session_id=session_id)
    procedural_stats = procedural_memory.get_stats()

    return {
        "working_memory": {
            "status": "implemented",
            "backend": "In-memory session scratchpad",
            "stats": working_stats,
            "recent_items": [item.model_dump() for item in recent_working],
        },
        "semantic_memory": {
            "status": "implemented",
            "backend": "ChromaDB (persistent vector store)",
            "stats": semantic_stats,
        },
        "episodic_memory": {
            "status": "implemented",
            "backend": "PostgreSQL (episodic_memories)",
            "stats": episodic_stats,
        },
        "procedural_memory": {
            "status": "implemented",
            "backend": "PostgreSQL (learning_versions)",
            "stats": procedural_stats,
        },
    }


@router.get("/episodes", response_model=EpisodeListResponse)
def list_episodes(
    session_id: Optional[str] = Query(default=None),
    outcome: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    episodic_memory: PostgresEpisodicMemory = Depends(get_episodic_memory),
) -> EpisodeListResponse:
    """List and filter persisted episodic memories with pagination."""
    items, total = episodic_memory.search_episodes(
        session_id=session_id,
        outcome=outcome,
        query_text=q,
        limit=limit,
        offset=offset,
    )
    return EpisodeListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[EpisodeResponse(**ep.model_dump()) for ep in items],
    )


@router.get("/episodes/{episode_id}", response_model=EpisodeResponse)
def get_episode(
    episode_id: str,
    episodic_memory: PostgresEpisodicMemory = Depends(get_episodic_memory),
) -> EpisodeResponse:
    """Retrieve a single episodic memory by episode ID or task ID."""
    ep = episodic_memory.get_by_id(episode_id) or episodic_memory.get_by_task_id(episode_id)
    if not ep:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Episode '{episode_id}' not found.",
        )
    return EpisodeResponse(**ep.model_dump())


@router.get("/procedures", response_model=List[ProcedureResponse])
def list_procedures(
    active_only: bool = Query(default=False),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> List[ProcedureResponse]:
    """List stored declarative procedures and their versions."""
    procs = procedural_memory.list_procedures(active_only=active_only)
    return [ProcedureResponse(**p.model_dump()) for p in procs]


@router.get("/procedures/match", response_model=List[ProcedureResponse])
def match_procedures(
    goal: str = Query(..., min_length=1),
    limit: int = Query(default=3, ge=1, le=10),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> List[ProcedureResponse]:
    """Match active, approved procedures relevant to a goal using deterministic scoring."""
    matches = procedural_memory.find_matching_procedures(goal=goal, limit=limit)
    return [ProcedureResponse(**p.model_dump()) for p in matches]


@router.get("/procedures/{procedure_key}", response_model=List[ProcedureResponse])
def get_procedure_history(
    procedure_key: str,
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> List[ProcedureResponse]:
    """Retrieve all preserved versions for a procedure key."""
    versions = procedural_memory.get_procedure_versions(procedure_key)
    if not versions:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Procedure '{procedure_key}' not found.",
        )
    return [ProcedureResponse(**p.model_dump()) for p in versions]


@router.post(
    "/procedures",
    response_model=ProcedureResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_procedure(
    payload: ProcedureCreateRequest,
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> ProcedureResponse:
    """Register a new declarative procedure or version."""
    template = ProcedureTemplate(
        procedure_key=payload.procedure_key,
        description=payload.description,
        steps_template=payload.steps_template,
        confidence_score=payload.confidence_score,
        is_active=payload.is_active,
        is_approved=payload.is_approved,
    )
    procedural_memory.register_procedure(template)
    versions = procedural_memory.get_procedure_versions(payload.procedure_key)
    return ProcedureResponse(**versions[0].model_dump())


@router.post(
    "/procedures/{procedure_key}/activate",
    response_model=ProcedureResponse,
)
def activate_procedure(
    procedure_key: str,
    payload: ProcedureActivateRequest,
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> ProcedureResponse:
    """Activate or deactivate a procedure version."""
    updated = procedural_memory.set_procedure_active(
        procedure_key=procedure_key,
        is_active=payload.is_active,
        version=payload.version,
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Procedure '{procedure_key}' (version={payload.version}) not found.",
        )
    return ProcedureResponse(**updated.model_dump())


@router.post(
    "/procedures/{procedure_key}/rollback",
    response_model=ProcedureResponse,
)
def rollback_procedure(
    procedure_key: str,
    payload: ProcedureRollbackRequest,
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> ProcedureResponse:
    """Rollback a procedure to its parent version or a specified earlier version."""
    rolled_back = procedural_memory.rollback_procedure(
        procedure_key=procedure_key,
        target_version=payload.target_version,
        reason=payload.reason,
    )
    if not rolled_back:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No rollback target found for procedure '{procedure_key}'.",
        )
    return ProcedureResponse(**rolled_back.model_dump())
