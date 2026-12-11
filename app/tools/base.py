"""Base tool interface, validation hooks, and execution result models."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    """Structured result returned by any tool execution."""

    tool_name: str
    tool_version: str = "1.0.0"
    permission: str = "read"
    success: bool
    output: Any = None
    error: Optional[str] = None
    requires_approval: bool = False
    duration_ms: Optional[float] = None


class BaseTool(ABC):
    """Abstract base class for explicitly registered EvoAgent tools."""

    name: str
    description: str
    version: str = "1.0.0"
    permission: str = "read"  # read | internal_write | external_write | high_impact
    is_external: bool = False
    requires_explicit_approval: bool = False
    idempotent: bool = False
    timeout_seconds: float = 15.0
    supported_operations: List[str] = []
    input_schema: Dict[str, Any] = {}
    output_schema: Dict[str, Any] = {}

    def validate_params(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Validate/normalize input parameters before execution. Raise ValueError on invalid input."""
        if not isinstance(params, dict):
            raise ValueError("Tool parameters must be a JSON object.")
        return params

    def validate_output(self, result: ToolResult) -> ToolResult:
        """Validate structured output before returning to the agent."""
        if not isinstance(result, ToolResult):
            raise ValueError("Tool must return a ToolResult instance.")
        return result

    @abstractmethod
    def execute(self, params: Dict[str, Any], user_id: Optional[str] = None) -> ToolResult:
        """Execute the tool with validated parameters in optional user scope."""

    def descriptor(self) -> Dict[str, Any]:
        """Return metadata describing this tool for prompts and APIs."""
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "permission": self.permission,
            "is_external": self.is_external,
            "requires_explicit_approval": self.requires_explicit_approval,
            "idempotent": self.idempotent,
            "timeout_seconds": self.timeout_seconds,
            "supported_operations": self.supported_operations,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
        }
