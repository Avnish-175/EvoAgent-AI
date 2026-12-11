"""Base tool interface and execution result models."""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    """Structured result returned by any tool execution."""

    tool_name: str
    success: bool
    output: Any = None
    error: Optional[str] = None
    requires_approval: bool = False


class BaseTool(ABC):
    """Abstract base class for explicitly registered EvoAgent tools."""

    name: str
    description: str
    permission: str = "read"  # read | internal_write | external_write | high_impact
    is_external: bool = False
    idempotent: bool = False
    input_schema: Dict[str, Any] = {}

    @abstractmethod
    def execute(self, params: Dict[str, Any]) -> ToolResult:
        """Execute the tool with validated parameters."""

    def descriptor(self) -> Dict[str, Any]:
        """Return metadata describing this tool for prompts and APIs."""
        return {
            "name": self.name,
            "description": self.description,
            "permission": self.permission,
            "is_external": self.is_external,
            "idempotent": self.idempotent,
            "input_schema": self.input_schema,
        }
