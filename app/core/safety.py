"""Safety guardrails, tool permission classification, and balanced autonomy policy."""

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

VALID_TOOL_PERMISSIONS: Set[str] = {
    "read",
    "internal_write",
    "external_write",
    "high_impact",
}

APPROVAL_REQUIRED_PERMISSIONS: Set[str] = {
    "external_write",
    "high_impact",
}


@dataclass(frozen=True)
class SafetyDecision:
    """Outcome of a safety policy evaluation."""

    allowed: bool
    requires_approval: bool
    reason: str
    permission: str = "unknown"


class SafetyPolicy:
    """Enforces balanced autonomy with explicit permission classification:
    - read / internal_write: permitted automatically if in explicit allowlist.
    - external_write / high_impact: always require explicit server-side approval.
    - Unknown tools or unknown permissions: denied by default.
    - Unrestricted shell, arbitrary Python execution, and source modification: permanently blocked.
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
        permission: str = "unknown",
        is_external: bool = False,
        requires_explicit_approval: bool = False,
        approved: bool = False,
    ) -> SafetyDecision:
        """Validate whether a tool invocation is permitted."""
        if tool_name in BLOCKED_CAPABILITIES:
            logger.warning("Blocked forbidden capability attempt: %s", tool_name)
            return SafetyDecision(
                allowed=False,
                requires_approval=False,
                permission=permission,
                reason=f"Capability '{tool_name}' is permanently prohibited by safety policy.",
            )

        if tool_name not in self._allowed_tools:
            logger.warning("Tool '%s' is not in explicit allowlist.", tool_name)
            return SafetyDecision(
                allowed=False,
                requires_approval=False,
                permission=permission,
                reason=f"Tool '{tool_name}' is not in the configured allowlist.",
            )

        if permission not in VALID_TOOL_PERMISSIONS:
            logger.warning("Tool '%s' has unknown permission '%s'; denying.", tool_name, permission)
            return SafetyDecision(
                allowed=False,
                requires_approval=False,
                permission=permission,
                reason=f"Tool '{tool_name}' has unrecognized permission '{permission}'.",
            )

        needs_approval = (
            (permission in APPROVAL_REQUIRED_PERMISSIONS)
            or requires_explicit_approval
            or (is_external and self._require_approval_for_external)
        )
        if needs_approval and not approved:
            logger.info(
                "Tool '%s' (permission=%s) requires explicit human approval.",
                tool_name,
                permission,
            )
            return SafetyDecision(
                allowed=False,
                requires_approval=True,
                permission=permission,
                reason=f"Action '{tool_name}' ({permission}) requires explicit user approval.",
            )

        return SafetyDecision(
            allowed=True,
            requires_approval=False,
            permission=permission,
            reason="Permitted by safety policy.",
        )

    @staticmethod
    def is_internal_operation_allowed(operation: str) -> bool:
        """Internal reasoning and memory operations are permitted automatically."""
        return operation not in BLOCKED_CAPABILITIES
