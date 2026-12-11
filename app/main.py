"""FastAPI application entry point for EvoAgent AI."""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.dependencies import get_semantic_memory
from app.api.routes import approvals, auth, health, learning, memory, tasks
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

app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(health.router, prefix=settings.api_prefix)
app.include_router(tasks.router, prefix=settings.api_prefix)
app.include_router(memory.router, prefix=settings.api_prefix)
app.include_router(learning.router, prefix=settings.api_prefix)
app.include_router(approvals.router, prefix=settings.api_prefix)
