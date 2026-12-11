"""WebResearchTool: controlled read-only web search and source extraction via provider abstraction."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from app.core.config import Settings, get_settings
from app.db.session import SessionLocal
from app.services.research_service import (
    ResearchService,
    clean_untrusted_web_text,
    validate_safe_public_url,
)
from app.tools.base import BaseTool, ToolResult


class _WebResearchInput(BaseModel):
    operation: Literal["search", "fetch_result", "extract_content", "summarize_sources"] = "search"
    query: str = ""
    url: str = ""
    sources: List[Dict[str, Any]] = Field(default_factory=list)
    max_results: int = Field(default=5, ge=1, le=10)


class WebResearchTool(BaseTool):
    """Read-only controlled web research tool using configured search provider."""

    name = "web_research"
    version = "1.0.0"
    description = (
        "Perform read-only web research using the configured search provider, "
        "extract bounded untrusted content from validated public URLs, or summarize sources."
    )
    permission = "read"
    is_external = False
    idempotent = True
    supported_operations = ["search", "fetch_result", "extract_content", "summarize_sources"]
    input_schema = {
        "type": "object",
        "properties": {
            "operation": {
                "type": "string",
                "enum": ["search", "fetch_result", "extract_content", "summarize_sources"],
            },
            "query": {"type": "string"},
            "url": {"type": "string"},
            "max_results": {"type": "integer"},
        },
        "required": ["operation"],
    }

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()

    def execute(self, params: Dict[str, Any], user_id: Optional[str] = None) -> ToolResult:
        if not user_id:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error="Authenticated user_id is required for web_research.",
            )
        try:
            req = _WebResearchInput(**params)
        except ValidationError as exc:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error=f"Invalid web_research input: {exc}",
            )

        db = SessionLocal()
        try:
            svc = ResearchService(db=db, settings=self._settings)

            if req.operation == "search":
                if not req.query.strip():
                    raise ValueError("search requires a non-empty 'query'.")
                res = svc.run_research(
                    user_id=user_id,
                    query=req.query.strip(),
                    max_results=req.max_results,
                    fetch_pages=False,
                )
                return ToolResult(
                    tool_name=self.name,
                    tool_version=self.version,
                    permission=self.permission,
                    success=(res.status == "completed"),
                    output=res.model_dump(mode="json"),
                    error=res.error_message,
                )

            if req.operation in ("fetch_result", "extract_content"):
                safe_url = validate_safe_public_url(req.url)
                text = svc.fetch_safe_url(safe_url)
                return ToolResult(
                    tool_name=self.name,
                    tool_version=self.version,
                    permission=self.permission,
                    success=True,
                    output={"url": safe_url, "extracted_text": text},
                )

            # summarize_sources
            citations = []
            for idx, src in enumerate(req.sources[: self._settings.research_max_results], start=1):
                title = str(src.get("title", "Source"))[:120]
                url = str(src.get("url", ""))
                text = clean_untrusted_web_text(str(src.get("extracted_text", "")), max_chars=400)
                citations.append(f"[{idx}] {title} ({url}): {text}")

            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=True,
                output={
                    "source_count": len(citations),
                    "cited_summary": "\n".join(citations) if citations else "No sources provided.",
                },
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error=f"web_research failed: {exc}",
            )
        finally:
            db.close()
