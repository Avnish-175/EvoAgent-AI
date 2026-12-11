"""FastAPI dependency injection providers."""

from functools import lru_cache

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.memory.semantic import SemanticMemoryStore
from app.memory.working import WorkingMemory
from app.services.task_service import TaskService
from app.tools.registry import ToolRegistry, build_default_tool_registry


@lru_cache(maxsize=1)
def get_working_memory() -> WorkingMemory:
    """Singleton working memory store for active sessions."""
    return WorkingMemory()


@lru_cache(maxsize=1)
def get_semantic_memory() -> SemanticMemoryStore:
    """Singleton ChromaDB semantic memory store."""
    cfg = get_settings()
    return SemanticMemoryStore(
        persist_directory=cfg.chroma_persist_directory,
        collection_name=f"{cfg.chroma_collection_prefix}_semantic_memory",
    )


@lru_cache(maxsize=1)
def get_tool_registry() -> ToolRegistry:
    """Singleton allowlisted tool registry."""
    return build_default_tool_registry(get_settings())


def get_task_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    tool_registry: ToolRegistry = Depends(get_tool_registry),
    working_memory: WorkingMemory = Depends(get_working_memory),
) -> TaskService:
    """Provide a request-scoped TaskService."""
    return TaskService(
        db=db,
        settings=settings,
        tool_registry=tool_registry,
        working_memory=working_memory,
    )
