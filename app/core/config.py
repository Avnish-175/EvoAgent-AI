"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List, Optional
from urllib.parse import quote_plus

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized configuration for EvoAgent AI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = Field(default="EvoAgent AI")
    app_env: str = Field(default="development")
    app_version: str = Field(default="0.1.0")
    debug: bool = Field(default=False)
    log_level: str = Field(default="INFO")

    # API
    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000)
    api_prefix: str = Field(default="/api/v1")
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")
    operator_api_key: str = Field(default="")

    # Phase 6.1: Authentication & JWT Settings
    auth_secret_key: str = Field(default="change-me-in-production-use-32-plus-bytes")
    auth_token_expire_minutes: int = Field(default=60, ge=5, le=10080)
    auth_cookie_name: str = Field(default="evoagent_access_token")
    auth_csrf_cookie_name: str = Field(default="evoagent_csrf_token")
    auth_cookie_secure: bool = Field(default=False)
    auth_max_failed_attempts: int = Field(default=5, ge=3, le=20)
    auth_lockout_minutes: int = Field(default=15, ge=1, le=1440)
    approval_expiration_minutes: int = Field(default=30, ge=1, le=1440)

    # Initial Admin Bootstrap (used only by `python -m app.core.bootstrap`)
    initial_admin_email: str = Field(default="")
    initial_admin_username: str = Field(default="")
    initial_admin_password: str = Field(default="")

    # LLM Provider
    llm_provider: str = Field(default="ollama")
    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_model: str = Field(default="qwen2.5:1.5b")
    ollama_timeout_seconds: float = Field(default=120.0)
    ollama_temperature: float = Field(default=0.2)
    ollama_num_ctx: int = Field(default=4096)
    ollama_num_thread: int = Field(default=4)
    ollama_num_predict: int = Field(default=512, ge=64, le=4096)
    ollama_max_retries: int = Field(default=2, ge=0, le=5)

    # PostgreSQL Database
    postgres_host: str = Field(default="localhost")
    postgres_port: int = Field(default=5432)
    postgres_user: str = Field(default="evoagent")
    postgres_password: str = Field(default="")
    postgres_db: str = Field(default="evoagent_db")
    database_url: Optional[str] = Field(default=None)
    db_pool_size: int = Field(default=5)
    db_max_overflow: int = Field(default=10)
    db_echo: bool = Field(default=False)

    # ChromaDB
    chroma_persist_directory: str = Field(default="./data/chromadb")
    chroma_collection_prefix: str = Field(default="evoagent")

    # Memory Retrieval Bounds
    memory_episodic_top_k: int = Field(default=3, ge=1, le=20)
    memory_semantic_top_k: int = Field(default=3, ge=1, le=20)
    memory_procedural_top_k: int = Field(default=2, ge=1, le=10)
    memory_max_context_chars: int = Field(default=2000, ge=200, le=12000)
    memory_weight_semantic: float = Field(default=0.35, ge=0.0, le=1.0)
    memory_weight_keyword: float = Field(default=0.30, ge=0.0, le=1.0)
    memory_weight_success: float = Field(default=0.20, ge=0.0, le=1.0)
    memory_weight_recency: float = Field(default=0.15, ge=0.0, le=1.0)

    # Phase 5: Scheduled Learning & Background Jobs
    learning_scheduler_enabled: bool = Field(default=False)
    learning_schedule_interval_hours: int = Field(default=6, ge=1, le=168)
    learning_batch_size: int = Field(default=20, ge=1, le=100)
    learning_lookback_days: int = Field(default=7, ge=1, le=90)
    learning_max_retries: int = Field(default=3, ge=0, le=10)
    learning_retry_backoff_seconds: int = Field(default=60, ge=5, le=3600)
    learning_job_timeout_seconds: int = Field(default=300, ge=30, le=3600)
    learning_consolidation_enabled: bool = Field(default=True)

    # Agent & Safety
    agent_max_plan_steps: int = Field(default=6, ge=1, le=20)
    agent_max_planning_attempts: int = Field(default=2, ge=1, le=5)
    agent_max_evaluation_attempts: int = Field(default=1, ge=1, le=3)
    agent_max_iterations: int = Field(default=10)
    tool_allowlist: str = Field(
        default="calculator,workspace_files,document_reader,data_analyzer,workspace_report_writer,web_research"
    )
    tool_execution_timeout_seconds: float = Field(default=15.0, ge=1.0, le=120.0)
    require_approval_for_external_actions: bool = Field(default=True)

    # Phase 8.1: Controlled User Workspaces & Document Limits
    workspace_root_directory: str = Field(default="./data/workspaces")
    workspace_max_file_bytes: int = Field(default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    workspace_max_pdf_pages: int = Field(default=30, ge=1, le=200)
    workspace_max_csv_rows: int = Field(default=5000, ge=10, le=50000)
    workspace_max_csv_cols: int = Field(default=50, ge=1, le=200)

    # Phase 8.2: Controlled Research & Reusable Workflows
    research_provider: str = Field(default="none")  # none | custom_json
    research_provider_url: str = Field(default="")
    research_api_key: str = Field(default="")
    research_max_results: int = Field(default=5, ge=1, le=20)
    research_max_content_chars: int = Field(default=3000, ge=200, le=12000)
    research_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)
    research_max_budget_requests: int = Field(default=5, ge=1, le=20)

    workflow_max_steps: int = Field(default=8, ge=1, le=20)
    workflow_max_tool_calls: int = Field(default=12, ge=1, le=30)
    workflow_max_retries: int = Field(default=1, ge=0, le=3)
    workflow_max_duration_seconds: float = Field(default=60.0, ge=5.0, le=300.0)

    # Phase 9.1 Evaluation Framework
    evaluation_max_batch_size: int = Field(default=50, ge=1, le=200)
    evaluation_default_timeout_seconds: float = Field(default=30.0, ge=1.0, le=120.0)
    evaluation_allow_llm_judge: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sqlalchemy_database_uri(self) -> str:
        """Build SQLAlchemy PostgreSQL (psycopg3) URI without hardcoding credentials."""
        if self.database_url:
            return self.database_url
        encoded_user = quote_plus(self.postgres_user)
        encoded_password = quote_plus(self.postgres_password)
        return (
            f"postgresql+psycopg://{encoded_user}:{encoded_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def allowed_tools(self) -> List[str]:
        """Parse comma-separated tool allowlist."""
        return [t.strip() for t in self.tool_allowlist.split(",") if t.strip()]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def cors_origins_list(self) -> List[str]:
        """Parse comma-separated allowed CORS origins."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
