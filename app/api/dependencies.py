"""FastAPI dependency injection providers."""

from functools import lru_cache

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.memory.episodic import PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory
from app.memory.semantic import SemanticMemoryStore
from app.memory.working import WorkingMemory
from app.services.learning_service import LearningService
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


def get_episodic_memory(db: Session = Depends(get_db)) -> PostgresEpisodicMemory:
    """Provide a request-scoped PostgreSQL episodic memory store."""
    return PostgresEpisodicMemory(db=db)


def get_procedural_memory(db: Session = Depends(get_db)) -> PostgresProceduralMemory:
    """Provide a request-scoped PostgreSQL procedural memory store."""
    return PostgresProceduralMemory(db=db)


def get_learning_service(db: Session = Depends(get_db)) -> LearningService:
    """Provide a request-scoped LearningService."""
    return LearningService(db=db)


def get_task_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    tool_registry: ToolRegistry = Depends(get_tool_registry),
    working_memory: WorkingMemory = Depends(get_working_memory),
    semantic_memory: SemanticMemoryStore = Depends(get_semantic_memory),
    episodic_memory: PostgresEpisodicMemory = Depends(get_episodic_memory),
    procedural_memory: PostgresProceduralMemory = Depends(get_procedural_memory),
    learning_service: LearningService = Depends(get_learning_service),
) -> TaskService:
    """Provide a request-scoped TaskService."""
    return TaskService(
        db=db,
        settings=settings,
        tool_registry=tool_registry,
        working_memory=working_memory,
        semantic_memory=semantic_memory,
        episodic_memory=episodic_memory,
        procedural_memory=procedural_memory,
        learning_service=learning_service,
    )
