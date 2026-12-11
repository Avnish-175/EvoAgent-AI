"""FastAPI dependency injection providers, authentication, and RBAC enforcement."""

from functools import lru_cache
import hmac
from typing import Callable, Optional

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.safety import SafetyPolicy
from app.db.models import UserModel
from app.db.session import get_db
from app.evaluation import (
    BenchmarkService,
    EvaluationDatasetService,
    EvaluationEngine,
    EvaluationReportService,
    EvaluationRunner,
    EvaluationScorer,
    PerformanceBenchmarkService,
    RegressionService,
)
from app.learning.job_manager import BackgroundJobManager
from app.learning.scheduler import ScheduledLearningService
from app.memory.episodic import PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory
from app.memory.semantic import SemanticMemoryStore
from app.memory.working import WorkingMemory
from app.services.approval_service import ApprovalService
from app.services.audit_service import AuditService
from app.services.auth_service import AuthError, AuthService
from app.services.learning_service import LearningService
from app.services.research_service import ResearchService
from app.services.task_service import TaskService
from app.services.workflow_service import WorkflowService
from app.services.workspace_service import WorkspaceService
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


@lru_cache(maxsize=1)
def get_workspace_service() -> WorkspaceService:
    """Singleton user-scoped WorkspaceService."""
    cfg = get_settings()
    return WorkspaceService(
        root_directory=cfg.workspace_root_directory,
        max_file_bytes=cfg.workspace_max_file_bytes,
    )


def get_episodic_memory(db: Session = Depends(get_db)) -> PostgresEpisodicMemory:
    """Provide a request-scoped PostgreSQL episodic memory store."""
    return PostgresEpisodicMemory(db=db)


def get_procedural_memory(db: Session = Depends(get_db)) -> PostgresProceduralMemory:
    """Provide a request-scoped PostgreSQL procedural memory store."""
    return PostgresProceduralMemory(db=db)


def get_learning_service(db: Session = Depends(get_db)) -> LearningService:
    """Provide a request-scoped LearningService."""
    return LearningService(db=db)


def get_audit_service(db: Session = Depends(get_db)) -> AuditService:
    """Provide a request-scoped AuditService."""
    return AuditService(db=db)


def get_approval_service(
    db: Session = Depends(get_db),
    tool_registry: ToolRegistry = Depends(get_tool_registry),
) -> ApprovalService:
    """Provide a request-scoped ApprovalService."""
    return ApprovalService(db=db, tool_registry=tool_registry)


def get_auth_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthService:
    """Provide a request-scoped AuthService."""
    return AuthService(db=db, settings=settings)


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


def get_research_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ResearchService:
    """Provide a request-scoped ResearchService."""
    return ResearchService(db=db, settings=settings)


def get_workflow_service(
    db: Session = Depends(get_db),
    tool_registry: ToolRegistry = Depends(get_tool_registry),
    settings: Settings = Depends(get_settings),
) -> WorkflowService:
    """Provide a request-scoped WorkflowService."""
    return WorkflowService(db=db, tool_registry=tool_registry, settings=settings)


def get_evaluation_dataset_service(
    db: Session = Depends(get_db),
) -> EvaluationDatasetService:
    """Provide a request-scoped EvaluationDatasetService."""
    return EvaluationDatasetService(db=db)


def get_evaluation_report_service(
    db: Session = Depends(get_db),
) -> EvaluationReportService:
    """Provide a request-scoped EvaluationReportService."""
    return EvaluationReportService(db=db)


def get_benchmark_service(
    db: Session = Depends(get_db),
) -> BenchmarkService:
    """Provide a request-scoped BenchmarkService."""
    return BenchmarkService(db=db)


def get_regression_service(
    db: Session = Depends(get_db),
) -> RegressionService:
    """Provide a request-scoped RegressionService."""
    return RegressionService(db=db)


def get_performance_benchmark_service(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PerformanceBenchmarkService:
    """Provide a request-scoped PerformanceBenchmarkService."""
    safety = SafetyPolicy(allowed_tools=settings.allowed_tools)
    tool_registry = build_tool_registry(safety_policy=safety, settings=settings, db=db)
    return PerformanceBenchmarkService(
        db=db,
        tool_registry=tool_registry,
        safety_policy=safety,
        settings=settings,
    )


def get_evaluation_runner(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    tool_registry: ToolRegistry = Depends(get_tool_registry),
) -> EvaluationRunner:
    """Provide a request-scoped EvaluationRunner."""
    safety = SafetyPolicy(
        allowed_tools=settings.allowed_tools,
        require_approval_for_external=settings.require_approval_for_external_actions,
    )
    return EvaluationRunner(
        db=db,
        dataset_service=EvaluationDatasetService(db=db),
        engine=EvaluationEngine(tool_registry=tool_registry, safety_policy=safety, settings=settings),
        scorer=EvaluationScorer(),
        settings=settings,
    )


def extract_request_token(
    request: Request,
    settings: Settings,
    authorization: Optional[str] = None,
) -> Optional[str]:
    """Extract bearer token from Authorization header or HttpOnly cookie."""
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    cookie_token = request.cookies.get(settings.auth_cookie_name)
    if cookie_token:
        return cookie_token.strip()
    return None


def get_current_user(
    request: Request,
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
    authorization: Optional[str] = Header(default=None),
) -> UserModel:
    """Authenticate the current user from Bearer token or HttpOnly cookie."""
    token = extract_request_token(request, settings, authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    try:
        return auth_service.validate_token(token)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc


def require_roles(*allowed_roles: str) -> Callable[..., UserModel]:
    """Dependency factory enforcing RBAC role membership."""

    def _checker(current_user: UserModel = Depends(get_current_user)) -> UserModel:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required role: {', '.join(allowed_roles)}.",
            )
        return current_user

    return _checker


require_operator = require_roles("operator", "admin")
require_admin = require_roles("admin")


def require_operator_auth(
    request: Request,
    settings: Settings = Depends(get_settings),
    auth_service: AuthService = Depends(get_auth_service),
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    authorization: Optional[str] = Header(default=None),
) -> Optional[UserModel]:
    """Authorize operator/admin users OR machine-to-machine OPERATOR_API_KEY."""
    token = extract_request_token(request, settings, authorization)
    expected = settings.operator_api_key.strip()

    if token:
        # Support machine-to-machine OPERATOR_API_KEY passed as Bearer token
        if expected and "." not in token and hmac.compare_digest(token, expected):
            return None
        try:
            user = auth_service.validate_token(token)
        except AuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc
        if user.role not in ("operator", "admin"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operator or admin role required.",
            )
        return user

    if expected and x_api_key and hmac.compare_digest(x_api_key.strip(), expected):
        return None

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Operator authentication required.",
    )
