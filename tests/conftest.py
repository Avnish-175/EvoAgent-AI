"""Shared pytest fixtures with strict isolation from production/dev databases."""

import os
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db import models  # noqa: F401
from app.llm.base import BaseLLMProvider, LLMMessage, LLMResponse
from app.memory.base import MemoryItem, MemoryQuery
from app.memory.semantic import SemanticMemoryStore


# Allow PostgreSQL JSONB columns to compile cleanly on SQLite in-memory test DBs
@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


def _resolve_test_database_url() -> str:
    """Return isolated test DB URL. Never allows targeting a non-test database."""
    env_url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not env_url:
        return "sqlite:///:memory:"

    parsed = urlparse(env_url)
    db_name = (parsed.path or "").lstrip("/").lower()
    if "test" not in db_name:
        raise RuntimeError(
            f"Refusing to run destructive test setup against non-test database '{db_name}'. "
            "TEST_DATABASE_URL database name must contain 'test'."
        )
    return env_url


class MockLLMProvider(BaseLLMProvider):
    """Deterministic mock LLM provider for unit and integration tests."""

    def __init__(self, plan_steps: Optional[List[Dict[str, Any]]] = None) -> None:
        self._plan_steps = plan_steps or [
            {
                "step_id": 1,
                "description": "Compute arithmetic expression",
                "action_type": "tool",
                "tool_name": "calculator",
                "tool_params": {"expression": "2 + 2"},
            }
        ]
        self.recorded_prompts: List[str] = []

    @property
    def provider_name(self) -> str:
        return "mock_ollama"

    @property
    def model_name(self) -> str:
        return "mock-qwen2.5:1.5b"

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        self.recorded_prompts.append(prompt)
        sys_lower = (system_prompt or "").lower()

        if "task planner" in sys_lower:
            import json
            return LLMResponse(
                content=json.dumps({"steps": self._plan_steps}),
                model=self.model_name,
                provider=self.provider_name,
            )
        if "result evaluator" in sys_lower:
            return LLMResponse(
                content='{"task_succeeded": true, "confidence": 0.9, "summary": "Goal satisfied.", "issues": []}',
                model=self.model_name,
                provider=self.provider_name,
            )
        if "reflection component" in sys_lower:
            return LLMResponse(
                content='{"what_worked": ["Used calculator accurately"], "what_failed": [], "improvement_notes": []}',
                model=self.model_name,
                provider=self.provider_name,
            )

        return LLMResponse(
            content="The result is 4.",
            model=self.model_name,
            provider=self.provider_name,
        )

    def chat(
        self,
        messages: List[LLMMessage],
        temperature: Optional[float] = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        last = messages[-1].content if messages else ""
        return self.generate(prompt=last)

    def health_check(self) -> Dict[str, Any]:
        return {
            "reachable": True,
            "provider": self.provider_name,
            "configured_model": self.model_name,
            "model_available": True,
        }


class MockSemanticMemory(SemanticMemoryStore):
    """In-memory mock for ChromaDB semantic memory."""

    def __init__(self, available: bool = True) -> None:
        super().__init__(persist_directory="./tmp_unused", collection_name="mock")
        self._available = available
        self.items: List[MemoryItem] = []

    def health_check(self) -> bool:
        return self._available

    def store(self, item: MemoryItem) -> str:
        if not self._available:
            raise RuntimeError("ChromaDB offline")
        self.items.append(item)
        return item.id

    def retrieve(self, query: MemoryQuery) -> List[MemoryItem]:
        if not self._available:
            return []
        return self.items[: query.top_k]


@pytest.fixture()
def db_engine():
    url = _resolve_test_database_url()
    if url.startswith("sqlite"):
        engine = create_engine(
            url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(engine, "connect")
        def _enable_sqlite_fk(dbapi_conn: Any, _rec: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    else:
        engine = create_engine(url)

    Base.metadata.create_all(bind=engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def db_session(db_engine) -> Session:
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def mock_llm() -> MockLLMProvider:
    return MockLLMProvider()


@pytest.fixture()
def mock_semantic_memory() -> MockSemanticMemory:
    return MockSemanticMemory(available=True)
