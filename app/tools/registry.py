"""Explicitly allowlisted Tool Registry with safety policy integration."""

from typing import Any, Dict, List, Optional

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.safety import SafetyPolicy
from app.tools.base import BaseTool, ToolResult
from app.tools.calculator import CalculatorTool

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
            approved=True,
        )
        if not decision.allowed:
            logger.warning(
                "Skipping registration of tool '%s': %s", tool.name, decision.reason
            )
            return
        self._tools[tool.name] = tool
        logger.info("Registered allowlisted tool: %s", tool.name)

    def get(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def list_tools(self) -> List[Dict[str, Any]]:
        return [tool.descriptor() for tool in self._tools.values()]

    def execute_tool(
        self,
        tool_name: str,
        params: Dict[str, Any],
        approved: bool = False,
    ) -> ToolResult:
        """Execute an allowlisted tool after safety policy verification."""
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
            approved=approved,
        )
        if not decision.allowed:
            return ToolResult(
                tool_name=tool_name,
                success=False,
                error=decision.reason,
                requires_approval=decision.requires_approval,
            )

        logger.info("Executing tool '%s' with params=%s", tool_name, params)
        return tool.execute(params)


def build_default_tool_registry(settings: Optional[Settings] = None) -> ToolRegistry:
    """Construct the default ToolRegistry with allowlisted Phase 1 tools."""
    cfg = settings or get_settings()
    policy = SafetyPolicy(
        allowed_tools=cfg.allowed_tools,
        require_approval_for_external=cfg.require_approval_for_external_actions,
    )
    registry = ToolRegistry(safety_policy=policy)
    registry.register(CalculatorTool())
    return registry
