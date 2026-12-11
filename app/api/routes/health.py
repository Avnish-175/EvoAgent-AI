"""Health, configuration, and tool inspection endpoints."""

from typing import Any, Dict

from fastapi import APIRouter, Depends
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from app.api.dependencies import get_semantic_memory, get_tool_registry
from app.core.config import Settings, get_settings
from app.db.models import TaskModel
from app.db.session import get_db
from app.llm.factory import get_llm_provider
from app.memory.semantic import SemanticMemoryStore
from app.tools.registry import ToolRegistry

router = APIRouter(tags=["System"])


@router.get("/health")
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    semantic_memory: SemanticMemoryStore = Depends(get_semantic_memory),
) -> Dict[str, Any]:
    """Report backend, PostgreSQL, Ollama, and ChromaDB readiness."""
    db_ok = False
    db_error = None
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        db_error = str(exc)

    llm = get_llm_provider(settings=settings)
    llm_status = llm.health_check()
    chroma_ok = semantic_memory.health_check()

    return {
        "status": "ok" if (db_ok and llm_status.get("reachable")) else "degraded",
        "app_name": settings.app_name,
        "version": settings.app_version,
        "database": {"backend": "postgresql", "connected": db_ok, "error": db_error},
        "llm": llm_status,
        "chromadb": {"ready": chroma_ok},
    }


@router.get("/config")
def get_public_config(settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    """Expose non-sensitive agent configuration for the dashboard."""
    return {
        "app_name": settings.app_name,
        "version": settings.app_version,
        "llm_provider": settings.llm_provider,
        "ollama_model": settings.ollama_model,
        "ollama_base_url": settings.ollama_base_url,
        "agent_max_plan_steps": settings.agent_max_plan_steps,
        "allowed_tools": settings.allowed_tools,
        "require_approval_for_external_actions": settings.require_approval_for_external_actions,
    }


@router.get("/tools")
def list_registered_tools(
    tool_registry: ToolRegistry = Depends(get_tool_registry),
) -> Dict[str, Any]:
    """List explicitly allowlisted tools registered with the agent."""
    return {"tools": tool_registry.list_tools()}


@router.get("/dashboard/summary")
def get_dashboard_summary(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Dict[str, Any]:
    """Aggregate task counts and recent activity for the React dashboard."""
    total_tasks = db.query(func.count(TaskModel.id)).scalar() or 0
    successful_tasks = (
        db.query(func.count(TaskModel.id))
        .filter(TaskModel.status == "completed")
        .scalar()
        or 0
    )
    failed_tasks = (
        db.query(func.count(TaskModel.id))
        .filter(TaskModel.status == "failed")
        .scalar()
        or 0
    )
    recent_tasks = (
        db.query(TaskModel)
        .order_by(TaskModel.created_at.desc())
        .limit(8)
        .all()
    )

    llm = get_llm_provider(settings=settings)
    llm_status = llm.health_check()

    return {
        "metrics": {
            "total_tasks": int(total_tasks),
            "successful_tasks": int(successful_tasks),
            "failed_tasks": int(failed_tasks),
        },
        "agent_status": {
            "status": "ready" if llm_status.get("reachable") else "llm_offline",
            "provider": settings.llm_provider,
            "model": settings.ollama_model,
            "llm_reachable": bool(llm_status.get("reachable")),
        },
        "recent_activity": [
            {
                "id": t.id,
                "session_id": t.session_id,
                "goal": t.goal,
                "status": t.status,
                "model_used": t.model_used,
                "created_at": t.created_at,
                "completed_at": t.completed_at,
            }
            for t in recent_tasks
        ],
    }
