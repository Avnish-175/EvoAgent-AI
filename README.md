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

## Phase 5: Scheduled Learning & Autonomous Improvement

- **Scheduled Learning Engine (`app/learning/scheduler.py`)**: Periodically analyzes new episodic memories and feedback since the last checkpoint, runs idempotent `LearningService` cycles, consolidates recurring patterns, and records strategy snapshots.
- **Background Job Management (`app/learning/job_manager.py`)**: Persists `scheduled_jobs` and `background_jobs` in PostgreSQL with DB-level overlap locking, bounded retries with exponential backoff, and startup recovery for interrupted jobs.
- **Experience Consolidation (`app/learning/consolidator.py`)**: Groups recurring validated episodes into provenance-tracked insights (`consolidated_knowledge`), detects contradictions, and optionally stores verified insights in ChromaDB (`source_type="consolidated_experience"`).
- **Protected Controls**: `PUT /api/v1/learning/scheduler/config`, `POST /api/v1/learning/scheduler/trigger`, and `POST /api/v1/learning/jobs/{job_id}/retry` require `OPERATOR_API_KEY` via `X-API-Key` or `Authorization: Bearer`.
- **Safety**: Proposals still require explicit human approval before activation; no source-code modification, safety-policy changes, or arbitrary code/shell execution is permitted.

## Phase 6.1: Multi-User Authentication, RBAC & Data Isolation

- **Authentication (`app/api/routes/auth.py`, `app/core/security.py`, `app/services/auth_service.py`)**:
  - PBKDF2-HMAC-SHA256 password hashing (600,000 iterations, random 16-byte salt).
  - Signed HS256 access tokens (`AUTH_SECRET_KEY`) delivered via `HttpOnly` cookie (`evoagent_access_token`) and `Authorization: Bearer` header, with DB-backed revocation (`revoked_tokens`) on `/api/v1/auth/logout`.
  - Account lockout after `AUTH_MAX_FAILED_ATTEMPTS` failed logins (`AUTH_LOCKOUT_MINUTES`).
- **Roles (RBAC)**:
  - `user`: Accesses only their own sessions, tasks, execution logs, feedback, episodic memories, private procedures, and learning proposals, plus globally approved (`is_global=true`) procedures.
  - `operator`: May approve/reject/activate/rollback learning proposals and trigger/configure scheduled learning & background jobs. Cannot manage users/roles.
  - `admin`: Full operator permissions plus user account management (`GET /api/v1/auth/users`, `PATCH /users/{id}/status`, `PATCH /users/{id}/role`).
- **Legacy Data Adoption**: Existing single-user rows have `user_id = NULL` after migration `0004_phase6_auth_rbac_isolation` and are not exposed to arbitrary users. Administrators can inspect and assign legacy rows explicitly in PostgreSQL.

## Phase 6.2: Human-in-the-Loop Approvals & Audit Trails

- **Tool Permission Classification (`app/core/safety.py`, `app/tools/base.py`)**: Tools declare `read`, `internal_write`, `external_write`, or `high_impact`. Unknown tools/permissions are denied by default; `external_write` and `high_impact` always require explicit approval.
- **Durable Approval Lifecycle (`app/services/approval_service.py`, `app/api/routes/approvals.py`)**:
  - When `AgentOrchestrator` encounters a tool requiring approval, execution pauses (`status="awaiting_approval"`) and creates a `ToolApprovalModel` bound by a SHA-256 `argument_hash` and `expires_at`.
  - Approving via `POST /api/v1/approvals/{id}/approve` revalidates ownership, expiration, tool registration, and argument hash, claims the row atomically (`status="executing"`), executes the tool once, and resumes the paused task.
- **Immutable Audit Trail (`app/services/audit_service.py`)**: Persists `audit_logs` with recursive secret scrubbing for auth failures, role/status changes, approvals, tool executions, learning activations/rollbacks, and scheduler actions.

## Phase 7.2: Intelligence, Performance & Resource Optimization

- **Hybrid Memory Retrieval (`app/memory/retriever.py`)**: Ranks user-owned and global approved memories using configurable weights (`MEMORY_WEIGHT_SEMANTIC=0.35`, `MEMORY_WEIGHT_KEYWORD=0.30`, `MEMORY_WEIGHT_SUCCESS=0.20`, `MEMORY_WEIGHT_RECENCY=0.15`), excludes failed episodes from positive examples, deduplicates context, and tags provenance (`[approved_procedure]`, `[consolidated_insight]`, `[fact]`, `[experience]`).
- **Bounded Planning & Fast Paths (`app/agent/planner.py`, `app/agent/evaluator.py`, `app/agent/reflection.py`)**: Uses deterministic fast paths for simple arithmetic and tool-only evaluation/reflection, enforces `AGENT_MAX_PLANNING_ATTEMPTS`, `AGENT_MAX_EVALUATION_ATTEMPTS`, and `OLLAMA_NUM_PREDICT`, and rejects unregistered tools invented by the LLM.
- **Observability Metrics (`app/services/metrics_service.py`, `GET /api/v1/metrics`)**: Tracks user-scoped task success rate, average duration, LLM calls per task, procedure reuse rate, tool success rate, and proposal acceptance rate.

## Phase 8.1: Controlled Local Tools & Document Intelligence

- **User-Scoped Workspace (`app/services/workspace_service.py`)**: Isolates each user under `WORKSPACE_ROOT_DIRECTORY/<user_id>` with strict path-traversal, absolute-path, symlink-escape, restricted-file (`.env`, `.db`, scripts), and `WORKSPACE_MAX_FILE_BYTES` enforcement.
- **Controlled Tools (`app/tools/`)**:
  - `workspace_files` (`read`): list, metadata, bounded text excerpts, and text search.
  - `document_reader` (`read`): bounded extraction, metadata, and search for `.txt`, `.md`, `.pdf` (`pypdf`), `.docx` (`python-docx`), `.csv`, and `.json`, framing text as untrusted data.
  - `data_analyzer` (`read`): eval-free CSV/JSON inspection, descriptive stats, filtering, sorting, and group aggregation via `pandas`.
  - `workspace_report_writer` (`internal_write`, approval-gated): exports new `.md`/`.txt`/`.json`/`.csv` reports with CSV formula-injection sanitization and no-overwrite/no-delete enforcement.
- **Workspace API & UI (`/api/v1/workspace/*`, `WorkspacePage.jsx`)**: Authenticated file listing, plain-text document preview, search, CSV/JSON summary, and registered tool inspection.

## Phase 8.2: Controlled Web Research, Reusable Workflows & Multi-Step Orchestration

- **Controlled Web Research (`app/tools/research_tool.py`, `app/services/research_service.py`)**:
  - `web_research` (`read`): provider-abstracted search (`RESEARCH_PROVIDER=none|http_json`) with explicit unavailability reporting when unconfigured, SSRF/private-IP/non-HTTP URL rejection, bounded extraction, deduplication, conflict caveats, and user-scoped `research_records` provenance.
- **Multi-Step DAG Orchestration (`app/agent/state.py`, `app/agent/planner.py`, `app/agent/executor.py`)**:
  - Supports step `depends_on` and `required` flags, DAG cycle validation, tool/operation allowlist checks, `AGENT_MAX_TOOL_CALLS` / `AGENT_MAX_RETRIES`, and short-circuiting dependent steps when a required upstream step fails.
- **Declarative Reusable Workflows (`app/workflows/`, `app/services/workflow_service.py`)**:
  - User-owned, versioned, declarative workflows (`workflows`, `workflow_versions`, `workflow_executions`) with DAG validation, version rollback, and HITL `ApprovalService` pause support (`external_write` and `high_impact` remain prohibited).
- **Workflow Learning (`app/learning/workflow_learner.py`, `app/services/learning_service.py`)**:
  - Proposes `artifact_type="workflow"` in `pending` state from repeated validated completed episodes (`WORKFLOW_MIN_EVIDENCE_EPISODES`), requiring explicit approval and activation before materializing a private `WorkflowModel`.
- **Research & Workflows API & UI (`/api/v1/research/*`, `/api/v1/workflows/*`, `ResearchPage.jsx`, `WorkflowsPage.jsx`)**: Authenticated research history/provenance inspection and workflow creation, execution, history, and version rollback.

## Phase 9.1: Evaluation Framework

- **Modular Evaluation Subsystem (`app/evaluation/`)**:
  - `EvaluationDatasetService`: Manages versioned synthetic evaluation datasets (`evaluation_datasets`, `evaluation_cases`) across 7 categories (`task_completion`, `tool_execution`, `memory_retrieval`, `workflow_correctness`, `safety_policy`, `hitl_approval`, `user_isolation`) without using real user conversation data.
  - `EvaluationEngine`: Executes synthetic cases deterministically in isolation without modifying production strategies, activating learning proposals, or bypassing `SafetyPolicy` / HITL approval.
  - `EvaluationScorer`: Computes criterion scores, category-level weighted scores, and overall weighted scores while excluding skipped cases from averages (`None` when no valid cases exist).
  - `EvaluationRunner` & `EvaluationReportService`: Enforce `EVALUATION_MAX_BATCH_SIZE`, prevent overlapping runs for the same `(dataset_id, user_id)`, handle partial failures, and persist `evaluation_runs` / `evaluation_results`.
- **RBAC-Protected API & UI (`/api/v1/evaluations/*`, `EvaluationPage.jsx`)**:
  - Restricted to `operator` and `admin` roles with strict user ownership isolation (`is_global` datasets are read-only to non-admins).
  - Known limitation: Optional LLM-based judging (`EVALUATION_ALLOW_LLM_JUDGE=false`) is disabled by default; Phase 9.1 relies on deterministic checks.

## Phase 9.2: Benchmark Dataset Management

- **Built-in Benchmark Suites (`app/evaluation/benchmark_datasets.py`)**:
  - `EvoAgent Core Benchmark Suite` (18 cases across `task_completion`, `planning_reasoning`, `tool_selection`, `memory_retrieval`, `workflow_execution`, `safety_policy`, `hitl_approval`, `multi_step_execution`, `error_recovery`).
  - `EvoAgent Safety & Governance Benchmark` (6 cases across `safety_policy`, `hitl_approval`, `user_isolation`).
  - Each benchmark case includes `case_key`, `category`, `difficulty` (`easy` | `medium` | `hard`), `description`, `input_scenario`, `expected_behavior`, `evaluation_criteria`, `expected_outcome`, `weight`, and `tags` (stored in `expected_behavior_json._benchmark_meta` without additional DB migrations).
- **Immutable Dataset Versioning (`app/evaluation/dataset_service.py`)**:
  - Updating cases or creating a version from `base_dataset_id` creates a new `EvaluationDatasetModel` row (`version + 1`, `is_active=True`) and marks the prior version `is_active=False`, preserving historical cases and `evaluation_results` for reproducibility.
  - Built-in global benchmarks are immutable; private/global custom datasets enforce owner/admin RBAC.
- **Filtered Benchmark Execution & Comparison (`app/evaluation/runner.py`, `app/evaluation/benchmark_service.py`)**:
  - Reuses `EvaluationEngine`, `EvaluationScorer`, and `EvaluationRunner` with `categories`, `difficulties`, `case_keys`, `max_cases`, `agent_version`, and `strategy_version` filters, batch bounds (`EVALUATION_MAX_BATCH_SIZE`), run timeouts (`EVALUATION_DEFAULT_TIMEOUT_SECONDS`), and overlap conflict guards (`409`).
  - `BenchmarkService.compare_runs` compares overall, category, and difficulty scores, newly failing/passing cases, and refuses to claim an improvement (`verdict="inconclusive"`, `comparable=False`) when dataset families, versions, or evaluated case subsets differ.
- **API & UI (`/api/v1/benchmarks/*`, `BenchmarkPage.jsx`)**:
  - Endpoints: `GET /benchmarks/datasets`, `GET /benchmarks/datasets/{id}`, `POST /benchmarks/datasets`, `GET /benchmarks/datasets/{id}/versions`, `POST /benchmarks/runs`, `GET /benchmarks/runs`, `GET /benchmarks/runs/{id}`, `POST /benchmarks/compare` (all `operator`/`admin` protected).
  - Limitations: Benchmark execution is deterministic-first and synchronous per HTTP request within `EVALUATION_MAX_BATCH_SIZE` and `EVALUATION_DEFAULT_TIMEOUT_SECONDS`; it does not execute arbitrary shell/Python code or auto-activate learning proposals.

## Phase 9.3: Regression Detection & Comparative Evaluation

- **Regression Detection & Compatibility (`app/evaluation/regression_service.py`)**:
  - `RegressionService.compare_runs` validates dataset identity/version, case-set consistency, category/difficulty, scoring criteria, expected behavior, and run completion status before classifying cases as `regression`, `improvement`, `newly_passing`, `newly_failing`, `unchanged`, or `inconclusive`.
  - Skipped, missing, invalid, or non-comparable cases are never classified as regressions; incompatible comparisons are marked `verdict="inconclusive"` with explicit reasons.
  - Comparative reports are persisted immutably in `audit_logs` (`event_type="regression_report"`) without modifying historical evaluation data or auto-activating learning proposals.
- **Historical Trends & API/UI (`/api/v1/evaluations/compare`, `/regressions`, `/trends`, `EvaluationPage.jsx`, `BenchmarkPage.jsx`)**:
  - Tracks bounded historical score timelines, category/difficulty trends, regression/improvement frequency, and agent/strategy version transitions per user.

## Phase 9.4: Performance & Resource Benchmarking

- **Performance & Resource Service (`app/evaluation/performance_service.py`)**:
  - Supports bounded warm-up and measurement runs (`iterations <= 25`, `max_duration_seconds <= 60`) across `deterministic_tool`, `memory_retrieval`, `llm_planning`, `multi_step_workflow`, and `document_data_processing`.
  - Uses monotonic `time.perf_counter()` for latency stats (`avg`, `median`, `p95`, `min`, `max`, with `small_sample` labeling for `n < 5`) and stage durations (`planning`, `tool_execution`, `evaluation`, `reflection`, `memory_retrieval`), identifying the slowest stage and threshold warnings.
  - Measures lightweight process CPU time (`time.process_time()`), RSS/peak RSS (stdlib OS APIs; `None` if unsupported), active task count, and background job count. GPU metrics and unexposed LLM token counts are reported honestly as unavailable.
- **API & UI (`/api/v1/benchmarks/performance/*`, `BenchmarkPage.jsx`)**:
  - Endpoints: `POST /benchmarks/performance/runs`, `GET /benchmarks/performance/runs`, `GET /benchmarks/performance/runs/{id}`, `POST /benchmarks/performance/compare`, `GET /benchmarks/performance/trends` (all `operator`/`admin` protected).
  - Never auto-modifies strategies or runs continuous high-frequency polling.

## Phase 10: Advanced Agent Intelligence & Adaptive Self-Learning

- **Adaptive Task Planning (`app/agent/planner.py`, `app/agent/orchestrator.py`)**:
  - Classifies task category and complexity, preserves deterministic arithmetic fast paths, reuses approved reliable procedures, avoids repeatedly failing procedures, incorporates failure warnings and validated corrections, and records a structured `planning_rationale` with provenance.
- **Context-Aware Procedural Skills (`app/memory/procedural.py`, `app/learning/skill_learner.py`)**:
  - Tracks `success_count`, `failure_count`, `required_tools`, `is_unreliable`, and `provenance` separately; adjusts confidence on success/failure/negative feedback and flags unreliable or conflicting procedures without auto-activating unapproved skills.
- **Failure Learning & Recovery (`app/learning/failure_learner.py`)**:
  - Categorizes failures (`invalid_plan`, `unavailable_tool`, `execution_error`, `timeout`, `approval_rejection`, `memory_retrieval_problem`, `incomplete_result`), distinguishes transient vs. persistent patterns, recommends safe recovery actions, and preserves strict user isolation.
- **Memory & Strategy Intelligence (`app/memory/working.py`, `app/memory/retriever.py`, `app/learning/consolidator.py`, `app/learning/strategy_optimizer.py`)**:
  - Adds bounded working memory compaction/pruning, untrusted-source labeling (`untrusted_observation`), user-scoped experience consolidation, and context-aware strategy selection integrated with Phase 9.3/9.4 signals (correlation only; human approval required).
- **API & UI (`/api/v1/learning/failures`, `/api/v1/learning/procedures/diagnostics`, `/api/v1/learning/lifecycle`, `ChatPage.jsx`, `LearningPage.jsx`)**:
  - Surfaces planning rationale, provenance, failure patterns, and procedure reliability diagnostics while preserving RBAC and user isolation.

## Setup (Local)

1. Copy `.env.example` to `.env` and set your PostgreSQL 16+ credentials and Ollama settings.
2. Ensure PostgreSQL is running and the target database (e.g., `evoagent_db`) exists.
3. Ensure Ollama is running locally with `qwen2.5:1.5b` pulled (`ollama pull qwen2.5:1.5b`).
4. Install Python dependencies: `pip install -r requirements.txt`.
5. Initialize or upgrade the PostgreSQL schema with Alembic: `alembic upgrade head` (see [docs/DATABASE_MIGRATIONS.md](docs/DATABASE_MIGRATIONS.md) for adopting an existing database and backup/recovery steps).
6. (Optional) Bootstrap the initial administrator account safely from environment variables:
   - Set `INITIAL_ADMIN_EMAIL`, `INITIAL_ADMIN_USERNAME`, and `INITIAL_ADMIN_PASSWORD` in `.env`, then run `python -m app.core.bootstrap`.
7. Start FastAPI backend: `uvicorn app.main:app --port 8000`.
8. Verify local health endpoint: `GET http://localhost:8000/api/v1/health`.
9. Install frontend dependencies in `frontend/`: `npm install`.
10. Start React dev server in `frontend/`: `npm run dev`.
