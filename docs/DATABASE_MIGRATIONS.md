# EvoAgent AI — PostgreSQL & Alembic Migration Guide

EvoAgent AI uses **Alembic** with **SQLAlchemy 2.0** and **psycopg3** (`postgresql+psycopg://`) to manage PostgreSQL 16+ schema changes.

Application startup (`app/main.py`) does **not** run `Base.metadata.create_all()` or Alembic migrations automatically. Schema changes must be applied explicitly using Alembic.

---

## 1. Alembic Configuration Overview

- `alembic.ini`: Points to the `alembic/` script directory. Credentials are **not** stored here.
- `alembic/env.py`: Reads `get_settings().sqlalchemy_database_uri` from `.env` / environment variables and binds `target_metadata = Base.metadata` (with `app.db.models` imported).
- `alembic/versions/`:
  - `0001_baseline_schema`: Non-destructively creates Phase 1.5 / Phase 2 tables (`agent_sessions`, `conversation_messages`, `tasks`, `execution_logs`, `task_feedback`, `episodic_memories`, `learning_versions`) if missing.
  - `0002_phase3_learning_schema`: Safely adds Phase 3 columns (`proposal_id`, `status`, `approved_by`, `approved_at`, `activated_at`, `updated_at`) to `learning_versions` and creates `learning_proposals` and `learning_runs` if missing.
  - `0003_phase5_scheduled_learning`: Adds Phase 5 tables (`scheduled_jobs`, `background_jobs`, `consolidated_knowledge`, `strategy_snapshots`) and indexes if missing.
  - `0004_phase6_auth_rbac_isolation`: Adds `users` and `revoked_tokens` tables, nullable `user_id` ownership foreign keys across user-owned tables, and `is_global` flags on `learning_versions` and `consolidated_knowledge`.
  - `0005_phase6_approvals_audit`: Adds `tool_approvals` and `audit_logs` tables with foreign keys, `argument_hash` / `idempotency_key` indexes, and `JSONB` metadata.
  - `0006_phase8_2_research_workflows`: Adds `research_records`, `workflows`, `workflow_versions`, and `workflow_executions` tables with user ownership foreign keys, indexes, and `JSONB` columns.
  - `0007_phase9_1_evaluation_framework`: Adds `evaluation_datasets`, `evaluation_cases`, `evaluation_runs`, and `evaluation_results` tables with user ownership foreign keys, indexes, and `JSONB` columns.

### Legacy Single-User Data Adoption (Phase 6.1)

Existing rows created before Phase 6.1 retain `user_id IS NULL` and are hidden from normal users. After creating an administrator/owner account via `/api/v1/auth/register`, you may inspect and assign legacy rows explicitly in `psql` if desired:

```sql
-- Example: assign legacy tasks and episodes to a specific user ID
UPDATE tasks SET user_id = '<OWNER_USER_ID>' WHERE user_id IS NULL;
UPDATE agent_sessions SET user_id = '<OWNER_USER_ID>' WHERE user_id IS NULL;
UPDATE episodic_memories SET user_id = '<OWNER_USER_ID>' WHERE user_id IS NULL;
```

All migrations follow a **non-destructive** policy: `downgrade()` functions do not drop tables or columns or delete user data.

---

## 2. Backup & Recovery Precautions (Required Before Existing DB Adoption)

Always create a full PostgreSQL backup before running or stamping migrations on an existing database:

```bash
pg_dump -h localhost -p 5432 -U evoagent -d evoagent_db -F c -f evoagent_pre_alembic.dump
```

To restore from backup if needed:

```bash
pg_restore -h localhost -p 5432 -U evoagent -d evoagent_db --clean --if-exists evoagent_pre_alembic.dump
```

---

## 3. Fresh Database Initialization

1. Ensure the target PostgreSQL database exists (e.g., `evoagent_db`) and `.env` is configured.
2. Apply all migrations from scratch:

```bash
alembic upgrade head
```

---

## 4. Adopting an Existing Database (Previously Initialized via `create_all()`)

First inspect the existing tables and `learning_versions` columns in `psql`:

```sql
\dt
\d learning_versions
```

### Case A: Database was created in Phase 1.5 or Phase 2 (no `learning_proposals` / `learning_runs`, no `proposal_id` on `learning_versions`)

1. Stamp the baseline revision without modifying existing tables:

```bash
alembic stamp 0001_baseline_schema
```

2. Upgrade to apply Phase 3 schema additions safely:

```bash
alembic upgrade head
```

### Case B: Database was already created with Phase 3 `create_all()` (all 9 tables and Phase 3 columns already exist)

Stamp directly to `head` (or stamp `0001_baseline_schema` and run `alembic upgrade head`, as `0002_phase3_learning_schema` checks existing tables/columns before altering):

```bash
alembic stamp head
```

---

## 5. Creating New Migrations

When modifying `app/db/models.py`:

```bash
alembic revision --autogenerate -m "describe_schema_change"
```

Always inspect the generated script in `alembic/versions/` before applying it—ensure no unintended destructive `drop_table` or `drop_column` statements are present.

---

## 6. Upgrading & Inspecting Migration History

- Upgrade to latest revision:
  ```bash
  alembic upgrade head
  ```
- Inspect current database revision:
  ```bash
  alembic current
  ```
- Inspect full migration history:
  ```bash
  alembic history --verbose
  ```
- Generate SQL offline without executing against a live DB:
  ```bash
  alembic upgrade head --sql
  ```
