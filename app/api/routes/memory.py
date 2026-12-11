"""Memory overview endpoints distinguishing implemented tiers from Phase 2+ placeholders."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_semantic_memory, get_working_memory
from app.memory.base import MemoryQuery
from app.memory.semantic import SemanticMemoryStore
from app.memory.working import WorkingMemory

router = APIRouter(prefix="/memory", tags=["Memory"])


@router.get("/overview")
def get_memory_overview(
    session_id: Optional[str] = Query(default=None),
    working_memory: WorkingMemory = Depends(get_working_memory),
    semantic_memory: SemanticMemoryStore = Depends(get_semantic_memory),
) -> Dict[str, Any]:
    """Return status and summaries for all four memory subsystems."""
    working_stats = working_memory.get_stats(session_id=session_id)
    recent_working = working_memory.retrieve(
        MemoryQuery(query_text="", session_id=session_id, top_k=10)
    )
    semantic_stats = semantic_memory.get_stats()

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
            "status": "placeholder",
            "phase": "Phase 2",
            "interface": "EpisodicMemoryInterface / NullEpisodicMemory",
            "description": "Structured task episode storage and retrieval (scheduled for Phase 2).",
        },
        "procedural_memory": {
            "status": "placeholder",
            "phase": "Phase 2+",
            "interface": "ProceduralMemoryInterface / NullProceduralMemory",
            "description": "Reusable action templates and versioned workflows (scheduled for Phase 2+).",
        },
    }
