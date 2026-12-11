"""Explicitly allowlisted Tool Registry with safety policy, schema validation, and timeout."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import inspect
import time
from typing import Any, Dict, List, Optional

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.safety import SafetyPolicy
from app.services.workspace_service import WorkspaceService
from app.tools.base import BaseTool, ToolResult
from app.tools.calculator import CalculatorTool
from app.tools.data_analyzer import StructuredDataTool
from app.tools.document_reader import DocumentReaderTool
from app.tools.research_tool import WebResearchTool
from app.tools.workspace_tools import WorkspaceFilesTool, WorkspaceReportWriterTool

logger = get_logger(__name__)


class ToolRegistry:
    """Maintains registered tools and enforces explicit allowlist + safety checks."""

    def __init__(self, safety_policy: SafetyPolicy) -> None:
        self._safety = safety_policy
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        """Register a tool only if it is in the configured allowlist."""
        decision = self._safety.check_tool_execution(
            tool_name=tool.name,
            permission=tool.permission,
            is_external=False,
            requires_explicit_approval=False,
            approved=True,
        )
        if not decision.allowed:
            logger.warning(
                "Skipping registration of tool '%s': %s", tool.name, decision.reason
            )
            return
        self._tools[tool.name] = tool
        logger.info("Registered allowlisted tool: %s (v%s, %s)", tool.name, tool.version, tool.permission)

    def get(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def list_tools(self) -> List[Dict[str, Any]]:
        return [tool.descriptor() for tool in self._tools.values()]

    def execute_tool(
        self,
        tool_name: str,
        params: Dict[str, Any],
        approved: bool = False,
        user_id: Optional[str] = None,
    ) -> ToolResult:
        """Execute an allowlisted tool after safety policy, input validation, and timeout checks."""
        tool = self._tools.get(tool_name)
        if tool is None:
            return ToolResult(
                tool_name=tool_name,
                success=False,
                error=f"Tool '{tool_name}' is not registered or not allowlisted.",
            )

        decision = self._safety.check_tool_execution(
            tool_name=tool_name,
            permission=tool.permission,
            is_external=tool.is_external,
            requires_explicit_approval=tool.requires_explicit_approval,
            approved=approved,
        )
        if not decision.allowed:
            return ToolResult(
                tool_name=tool_name,
                tool_version=tool.version,
                permission=tool.permission,
                success=False,
                error=decision.reason,
                requires_approval=decision.requires_approval,
            )

        try:
            validated_params = tool.validate_params(params)
        except Exception as exc:
            return ToolResult(
                tool_name=tool_name,
                tool_version=tool.version,
                permission=tool.permission,
                success=False,
                error=f"Invalid tool parameters: {exc}",
            )

        logger.info("Executing tool '%s' (user_id=%s)", tool_name, user_id)
        start = time.perf_counter()
        sig = inspect.signature(tool.execute)
        accepts_user_id = "user_id" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                if accepts_user_id:
                    future = pool.submit(tool.execute, validated_params, user_id)
                else:
                    future = pool.submit(tool.execute, validated_params)
                result = future.result(timeout=tool.timeout_seconds)
            result = tool.validate_output(result)
            result.duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            return result
        except FuturesTimeoutError:
            logger.error("Tool '%s' timed out after %.1fs", tool_name, tool.timeout_seconds)
            return ToolResult(
                tool_name=tool_name,
                tool_version=tool.version,
                permission=tool.permission,
                success=False,
                error=f"Tool '{tool_name}' timed out after {tool.timeout_seconds}s.",
                duration_ms=round((time.perf_counter() - start) * 1000.0, 2),
            )
        except Exception as exc:
            logger.error("Tool '%s' execution error: %s", tool_name, exc)
            return ToolResult(
                tool_name=tool_name,
                tool_version=tool.version,
                permission=tool.permission,
                success=False,
                error=f"Tool execution error: {exc}",
                duration_ms=round((time.perf_counter() - start) * 1000.0, 2),
            )


def build_default_tool_registry(settings: Optional[Settings] = None) -> ToolRegistry:
    """Construct the default ToolRegistry with allowlisted Phase 1-8.1 tools."""
    cfg = settings or get_settings()
    policy = SafetyPolicy(
        allowed_tools=cfg.allowed_tools,
        require_approval_for_external=cfg.require_approval_for_external_actions,
    )
    ws_service = WorkspaceService(
        root_directory=cfg.workspace_root_directory,
        max_file_bytes=cfg.workspace_max_file_bytes,
    )
    registry = ToolRegistry(safety_policy=policy)
    registry.register(CalculatorTool())
    registry.register(WorkspaceFilesTool(ws_service))
    registry.register(
        DocumentReaderTool(
            workspace_service=ws_service,
            max_file_bytes=cfg.workspace_max_file_bytes,
            max_pdf_pages=cfg.workspace_max_pdf_pages,
        )
    )
    registry.register(
        StructuredDataTool(
            workspace_service=ws_service,
            max_file_bytes=cfg.workspace_max_file_bytes,
            max_rows=cfg.workspace_max_csv_rows,
            max_cols=cfg.workspace_max_csv_cols,
        )
    )
    registry.register(WorkspaceReportWriterTool(ws_service))
    registry.register(WebResearchTool(cfg))
    return registry
