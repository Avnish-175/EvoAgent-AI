"""Safety guardrails and balanced autonomy policy enforcement."""

from dataclasses import dataclass
from typing import Iterable, Set

from app.core.logging import get_logger

logger = get_logger(__name__)

# Actions permanently blocked in EvoAgent AI
BLOCKED_CAPABILITIES: Set[str] = {
    "unrestricted_shell",
    "arbitrary_python_exec",
    "self_source_modification",
}


@dataclass(frozen=True)
class SafetyDecision:
    """Outcome of a safety policy evaluation."""

    allowed: bool
    requires_approval: bool
    reason: str


class SafetyPolicy:
    """Enforces balanced autonomy:
    - Internal reasoning and memory operations are automatic.
    - Only explicitly allowlisted tools may execute.
    - External actions require explicit approval when configured.
    - Unrestricted shell, arbitrary code execution, and source modification are forbidden.
    """

    def __init__(
        self,
        allowed_tools: Iterable[str],
        require_approval_for_external: bool = True,
    ) -> None:
        self._allowed_tools: Set[str] = set(allowed_tools)
        self._require_approval_for_external = require_approval_for_external

    def check_tool_execution(
        self,
        tool_name: str,
        is_external: bool = False,
        approved: bool = False,
    ) -> SafetyDecision:
        """Validate whether a tool invocation is permitted."""
        if tool_name in BLOCKED_CAPABILITIES:
            logger.warning("Blocked forbidden capability attempt: %s", tool_name)
            return SafetyDecision(
                allowed=False,
                requires_approval=False,
                reason=f"Capability '{tool_name}' is permanently prohibited by safety policy.",
            )

        if tool_name not in self._allowed_tools:
            logger.warning("Tool '%s' is not in explicit allowlist.", tool_name)
            return SafetyDecision(
                allowed=False,
                requires_approval=False,
                reason=f"Tool '{tool_name}' is not in the configured allowlist.",
            )

        if is_external and self._require_approval_for_external and not approved:
            logger.info("External tool '%s' requires user approval.", tool_name)
            return SafetyDecision(
                allowed=False,
                requires_approval=True,
                reason=f"External action '{tool_name}' requires explicit user approval.",
            )

        return SafetyDecision(
            allowed=True,
            requires_approval=False,
            reason="Permitted by safety policy.",
        )

    @staticmethod
    def is_internal_operation_allowed(operation: str) -> bool:
        """Internal reasoning and memory operations are permitted automatically."""
        return operation not in BLOCKED_CAPABILITIES
