"""FastAPI application entry point for EvoAgent AI."""

from contextlib import asynccontextmanager
import hmac
from typing import AsyncGenerator

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.dependencies import get_semantic_memory
from app.api.routes import approvals, auth, benchmarks, evaluations, health, learning, memory, research, tasks, workflows, workspace
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.learning.scheduler import SchedulerRunner

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifecycle hooks (schema migrations are managed via Alembic)."""
    logger.info("Starting %s v%s", settings.app_name, settings.app_version)
    runner = SchedulerRunner(
        settings_factory=get_settings,
        semantic_memory=get_semantic_memory(),
    )
    runner.start()
    yield
    runner.stop()
    logger.info("Shutting down %s", settings.app_name)


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Independent, general-purpose self-learning AI agent backend.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def csrf_protection_middleware(request: Request, call_next):
    """Enforce double-submit CSRF validation for cookie-authenticated mutations."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        path = request.url.path
        csrf_exempt = {
            f"{settings.api_prefix}/auth/login",
            f"{settings.api_prefix}/auth/register",
        }
        has_auth_cookie = bool(request.cookies.get(settings.auth_cookie_name))
        has_header_auth = bool(
            request.headers.get("authorization") or request.headers.get("x-api-key")
        )
        if path not in csrf_exempt and has_auth_cookie and not has_header_auth:
            csrf_cookie = request.cookies.get(settings.auth_csrf_cookie_name, "")
            csrf_header = request.headers.get("x-csrf-token", "")
            if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "CSRF token missing or invalid."},
                )
    return await call_next(request)

app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(health.router, prefix=settings.api_prefix)
app.include_router(tasks.router, prefix=settings.api_prefix)
app.include_router(memory.router, prefix=settings.api_prefix)
app.include_router(learning.router, prefix=settings.api_prefix)
app.include_router(approvals.router, prefix=settings.api_prefix)
app.include_router(workspace.router, prefix=settings.api_prefix)
app.include_router(research.router, prefix=settings.api_prefix)
app.include_router(workflows.router, prefix=settings.api_prefix)
app.include_router(evaluations.router, prefix=settings.api_prefix)
app.include_router(benchmarks.router, prefix=settings.api_prefix)
