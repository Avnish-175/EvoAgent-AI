"""Controlled workspace file-inspection and approval-gated report-writer tools."""

from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from app.services.workspace_service import WorkspaceService, sanitize_csv_cell
from app.tools.base import BaseTool, ToolResult


class _WorkspaceFilesInput(BaseModel):
    operation: Literal["list", "metadata", "read_excerpt", "search"] = "list"
    path: str = ""
    query: str = ""
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)
    max_chars: int = Field(default=4000, ge=100, le=12000)


class WorkspaceFilesTool(BaseTool):
    """Read-only workspace file inspection tool scoped strictly to the authenticated user."""

    name = "workspace_files"
    version = "1.0.0"
    description = (
        "Inspect files inside the user's authorized workspace: list files, "
        "read file metadata, read bounded text excerpts, or search text."
    )
    permission = "read"
    is_external = False
    idempotent = True
    supported_operations = ["list", "metadata", "read_excerpt", "search"]
    input_schema = {
        "type": "object",
        "properties": {
            "operation": {"type": "string", "enum": ["list", "metadata", "read_excerpt", "search"]},
            "path": {"type": "string"},
            "query": {"type": "string"},
            "offset": {"type": "integer"},
            "limit": {"type": "integer"},
            "max_chars": {"type": "integer"},
        },
        "required": ["operation"],
    }

    def __init__(self, workspace_service: WorkspaceService) -> None:
        self._ws = workspace_service

    def execute(self, params: Dict[str, Any], user_id: Optional[str] = None) -> ToolResult:
        if not user_id:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error="Authenticated user_id is required for workspace operations.",
            )
        try:
            req = _WorkspaceFilesInput(**params)
        except ValidationError as exc:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error=f"Invalid workspace_files input: {exc}",
            )

        try:
            if req.operation == "list":
                out = self._ws.list_files(
                    user_id=user_id, subpath=req.path, limit=req.limit, offset=req.offset
                )
            elif req.operation == "metadata":
                out = self._ws.get_file_metadata(user_id=user_id, relative_path=req.path)
            elif req.operation == "read_excerpt":
                out = self._ws.read_text_excerpt(
                    user_id=user_id,
                    relative_path=req.path,
                    offset=req.offset,
                    max_chars=req.max_chars,
                )
            else:
                out = self._ws.search_text(
                    user_id=user_id, query=req.query, subpath=req.path, limit=req.limit
                )
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=True,
                output=out,
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error=str(exc),
            )


class _ReportWriteInput(BaseModel):
    path: str = Field(..., min_length=1, max_length=255)
    content: str = Field(..., min_length=1, max_length=200000)


class WorkspaceReportWriterTool(BaseTool):
    """Approval-gated internal_write tool that exports new analysis reports (no overwrite/delete)."""

    name = "workspace_report_writer"
    version = "1.0.0"
    description = (
        "Write a new analysis report (.md, .txt, .json, or .csv) into the user's workspace. "
        "Requires explicit approval and never overwrites or deletes existing files."
    )
    permission = "internal_write"
    is_external = False
    requires_explicit_approval = True
    idempotent = False
    supported_operations = ["write_new_report"]
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "Relative path such as reports/summary.md"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    }

    def __init__(self, workspace_service: WorkspaceService) -> None:
        self._ws = workspace_service

    def execute(self, params: Dict[str, Any], user_id: Optional[str] = None) -> ToolResult:
        if not user_id:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error="Authenticated user_id is required to write a workspace report.",
            )
        try:
            req = _ReportWriteInput(**params)
        except ValidationError as exc:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error=f"Invalid report writer input: {exc}",
            )

        content = req.content
        if req.path.lower().endswith(".csv"):
            # Neutralize formula injection line-by-line
            safe_lines = []
            for line in content.splitlines():
                cells = [sanitize_csv_cell(c) for c in line.split(",")]
                safe_lines.append(",".join(cells))
            content = "\n".join(safe_lines)

        try:
            out = self._ws.write_new_report(
                user_id=user_id, relative_path=req.path, content=content
            )
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=True,
                output=out,
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self.name,
                tool_version=self.version,
                permission=self.permission,
                success=False,
                error=str(exc),
            )
