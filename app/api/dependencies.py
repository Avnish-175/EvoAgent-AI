"""FastAPI dependency injection providers."""

from functools import lru_cache
import hmac
from typing import Optional

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.learning.job_manager import BackgroundJobManager
from app.learning.scheduler import ScheduledLearningService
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


def get_job_manager(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> BackgroundJobManager:
    """Provide a request-scoped BackgroundJobManager."""
    return BackgroundJobManager(
        db=db,
        max_retries=settings.learning_max_retries,
        backoff_seconds=settings.learning_retry_backoff_seconds,
    )


def get_scheduled_learning_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    semantic_memory: SemanticMemoryStore = Depends(get_semantic_memory),
) -> ScheduledLearningService:
    """Provide a request-scoped ScheduledLearningService."""
    return ScheduledLearningService(
        db=db,
        settings=settings,
        semantic_memory=semantic_memory,
    )


def require_operator_auth(
    settings: Settings = Depends(get_settings),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None),
) -> str:
    """Protect sensitive scheduler/job endpoints using OPERATOR_API_KEY."""
    expected = settings.operator_api_key.strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operator authentication is not configured (set OPERATOR_API_KEY).",
        )

    token = x_api_key
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()

    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing operator API key.",
        )
    return "operator"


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
