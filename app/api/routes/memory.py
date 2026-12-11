"""Memory API endpoints with user-scoped data isolation and global/private procedure separation."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import (
    get_current_user,
    get_episodic_memory,
    get_procedural_memory,
    get_semantic_memory,
    get_working_memory,
)
from app.db.models import UserModel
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
    current_user: UserModel = Depends(get_current_user),
    working_memory: WorkingMemory = Depends(get_working_memory),
    semantic_memory: SemanticMemoryStore = Depends(get_semantic_memory),
    episodic_memory: PostgresEpisodicMemory = Depends(get_episodic_memory),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> Dict[str, Any]:
    """Return status and user-scoped summaries for all four memory subsystems."""
    scoped_session = f"{current_user.id}:{session_id}" if session_id else None
    working_stats = working_memory.get_stats(session_id=scoped_session)
    recent_working = (
        working_memory.retrieve(
            MemoryQuery(
                query_text="",
                user_id=current_user.id,
                session_id=scoped_session,
                top_k=10,
            )
        )
        if scoped_session
        else []
    )
    semantic_stats = semantic_memory.get_stats()
    episodic_stats = episodic_memory.get_stats(
        session_id=session_id, user_id=current_user.id
    )
    procedural_stats = procedural_memory.get_stats(user_id=current_user.id)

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
    current_user: UserModel = Depends(get_current_user),
    episodic_memory: PostgresEpisodicMemory = Depends(get_episodic_memory),
) -> EpisodeListResponse:
    """List and filter episodic memories owned by the authenticated user."""
    items, total = episodic_memory.search_episodes(
        user_id=current_user.id,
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
    current_user: UserModel = Depends(get_current_user),
    episodic_memory: PostgresEpisodicMemory = Depends(get_episodic_memory),
) -> EpisodeResponse:
    """Retrieve a single episodic memory owned by the authenticated user."""
    ep = episodic_memory.get_by_id(
        episode_id, user_id=current_user.id
    ) or episodic_memory.get_by_task_id(episode_id, user_id=current_user.id)
    if not ep:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Episode '{episode_id}' not found.",
        )
    return EpisodeResponse(**ep.model_dump())


@router.get("/procedures", response_model=List[ProcedureResponse])
def list_procedures(
    active_only: bool = Query(default=False),
    current_user: UserModel = Depends(get_current_user),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> List[ProcedureResponse]:
    """List global approved procedures and the user's private procedures."""
    procs = procedural_memory.list_procedures(
        active_only=active_only, user_id=current_user.id
    )
    return [ProcedureResponse(**p.model_dump()) for p in procs]


@router.get("/procedures/match", response_model=List[ProcedureResponse])
def match_procedures(
    goal: str = Query(..., min_length=1),
    limit: int = Query(default=3, ge=1, le=10),
    current_user: UserModel = Depends(get_current_user),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> List[ProcedureResponse]:
    """Match active, approved global or user-owned procedures relevant to a goal."""
    matches = procedural_memory.find_matching_procedures(
        goal=goal, user_id=current_user.id, limit=limit
    )
    return [ProcedureResponse(**p.model_dump()) for p in matches]


@router.get("/procedures/{procedure_key}", response_model=List[ProcedureResponse])
def get_procedure_history(
    procedure_key: str,
    current_user: UserModel = Depends(get_current_user),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> List[ProcedureResponse]:
    """Retrieve versions for a global or user-owned procedure key."""
    versions = procedural_memory.get_procedure_versions(
        procedure_key, user_id=current_user.id
    )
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
    current_user: UserModel = Depends(get_current_user),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> ProcedureResponse:
    """Register a private user procedure (or global if operator/admin)."""
    is_global = current_user.role in ("operator", "admin")
    template = ProcedureTemplate(
        user_id=current_user.id,
        is_global=is_global,
        procedure_key=payload.procedure_key,
        description=payload.description,
        steps_template=payload.steps_template,
        confidence_score=payload.confidence_score,
        is_active=payload.is_active,
        is_approved=payload.is_approved if is_global else True,
    )
    procedural_memory.register_procedure(template)
    versions = procedural_memory.get_procedure_versions(
        payload.procedure_key, user_id=current_user.id
    )
    return ProcedureResponse(**versions[0].model_dump())


@router.post(
    "/procedures/{procedure_key}/activate",
    response_model=ProcedureResponse,
)
def activate_procedure(
    procedure_key: str,
    payload: ProcedureActivateRequest,
    current_user: UserModel = Depends(get_current_user),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> ProcedureResponse:
    """Activate or deactivate a procedure owned by the user (or global for operator/admin)."""
    versions = procedural_memory.get_procedure_versions(
        procedure_key, user_id=current_user.id
    )
    if not versions:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Procedure '{procedure_key}' not found.",
        )
    if versions[0].user_id != current_user.id and current_user.role not in ("operator", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only operators or admins can modify global procedures.",
        )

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
    current_user: UserModel = Depends(get_current_user),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
) -> ProcedureResponse:
    """Rollback a procedure owned by the user (or global for operator/admin)."""
    versions = procedural_memory.get_procedure_versions(
        procedure_key, user_id=current_user.id
    )
    if not versions:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Procedure '{procedure_key}' not found.",
        )
    if versions[0].user_id != current_user.id and current_user.role not in ("operator", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only operators or admins can rollback global procedures.",
        )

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
