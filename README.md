# EvoAgent AI (Phase 1.5 Architecture)

An independent, general-purpose, CPU-only self-learning AI agent built with Python, FastAPI, LangGraph, Ollama (`qwen2.5:1.5b`), PostgreSQL 16+ (`psycopg3`), ChromaDB, SQLAlchemy 2.0, Pydantic, and a React + Vite dashboard.

## Architecture Overview

- **Backend (`app/`)**:
  - `app/main.py`: FastAPI entry point with lifecycle management and CORS.
  - `app/core/`: Environment-based `Settings`, structured logging, and `SafetyPolicy` (balanced autonomy, explicit tool allowlist, blocked unsafe capabilities).
  - `app/llm/`: `BaseLLMProvider` abstraction + CPU-configured `OllamaClient` (`num_gpu=0`, default `qwen2.5:1.5b`).
  - `app/tools/`: `ToolRegistry` with explicit allowlist and AST-safe `CalculatorTool` (no `eval`/`exec`).
  - `app/agent/`: LangGraph `AgentOrchestrator` (`plan -> execute -> evaluate -> reflect`), `TaskPlanner`, `TaskExecutor`, `ResultEvaluator`, and `ReflectionComponent`.
  - `app/db/`: SQLAlchemy 2.0 ORM models for PostgreSQL (`JSONB` metadata fields) covering sessions, conversation messages, tasks, preserved execution logs, user feedback, and versioned/reversible learning artifacts.
  - `app/memory/` & `app/learning/`: Working memory, ChromaDB-backed semantic memory, and clean Phase 2+ interfaces for episodic memory, procedural memory, feedback processing, experience evaluation, skill learning, and strategy optimization.
- **Frontend (`frontend/`)**:
  - React (JavaScript) + Vite + React Router + Axios dashboard with six pages:
    - **Dashboard**: Task metrics, agent status, and recent activity.
    - **AI Agent Chat**: Chat-style task submission, execution trace, and feedback.
    - **Memory Management**: Working/Semantic (implemented) vs. Episodic/Procedural (Phase 2+ placeholders).
    - **Task History**: Task list, details, and preserved execution logs.
    - **Learning Center**: Feedback history, learning versions, and Phase 2+ learning interfaces.
    - **Settings**: LLM provider, Ollama model override, backend health, and allowlisted tools.

## Setup (Local)

1. Copy `.env.example` to `.env` and set your PostgreSQL 16+ credentials and Ollama settings.
2. Ensure PostgreSQL is running and the target database (e.g., `evoagent_db`) exists.
3. Ensure Ollama is running locally with `qwen2.5:1.5b` pulled (`ollama pull qwen2.5:1.5b`).
4. Install Python dependencies: `pip install -r requirements.txt`.
5. Initialize or upgrade the PostgreSQL schema with Alembic: `alembic upgrade head` (see [docs/DATABASE_MIGRATIONS.md](docs/DATABASE_MIGRATIONS.md) for adopting an existing database).
6. Start FastAPI backend: `uvicorn app.main:app --reload --port 8000`.
7. Install frontend dependencies in `frontend/`: `npm install`.
8. Start React dev server in `frontend/`: `npm run dev`.
