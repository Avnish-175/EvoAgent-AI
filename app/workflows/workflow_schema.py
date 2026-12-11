"""Pydantic schemas and DAG validation for declarative reusable workflows."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.safety import APPROVAL_REQUIRED_PERMISSIONS
from app.tools.registry import ToolRegistry


class WorkflowValidationError(Exception):
    """Raised when a workflow definition fails schema, tool, or DAG validation."""


class WorkflowStepSchema(BaseModel):
    step_id: int = Field(..., ge=1)
    name: str = Field(..., min_length=1, max_length=128)
    tool_name: str = Field(..., min_length=1, max_length=128)
    operation: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    depends_on: List[int] = Field(default_factory=list)
    required: bool = True


class WorkflowDefinitionSchema(BaseModel):
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    steps: List[WorkflowStepSchema] = Field(..., min_length=1, max_length=20)
    output_mapping: Dict[str, str] = Field(default_factory=dict)
    max_steps: int = Field(default=8, ge=1, le=20)
    max_duration_seconds: float = Field(default=60.0, ge=5.0, le=300.0)


class WorkflowCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    description: str = Field(..., min_length=2, max_length=2000)
    definition: WorkflowDefinitionSchema


class WorkflowUpdateRequest(BaseModel):
    description: Optional[str] = Field(default=None, min_length=2, max_length=2000)
    definition: WorkflowDefinitionSchema


class WorkflowExecuteRequest(BaseModel):
    inputs: Dict[str, Any] = Field(default_factory=dict)


class WorkflowRollbackRequest(BaseModel):
    target_version: Optional[int] = Field(default=None, ge=1)
    reason: str = Field(default="Manual workflow rollback", min_length=1, max_length=500)


class WorkflowVersionResponse(BaseModel):
    id: str
    workflow_id: str
    version: int
    parent_version_id: Optional[str] = None
    definition_json: Dict[str, Any]
    is_active: bool
    rollback_reason: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class WorkflowResponse(BaseModel):
    id: str
    user_id: str
    name: str
    description: str
    current_version: int
    is_active: bool
    is_learned: bool
    is_approved: bool
    created_at: datetime
    updated_at: datetime
    active_definition: Optional[Dict[str, Any]] = None

    model_config = {"from_attributes": True}


class WorkflowExecutionResponse(BaseModel):
    id: str
    workflow_id: str
    workflow_version: int
    user_id: str
    status: str
    inputs_json: Dict[str, Any]
    step_results_json: List[Dict[str, Any]]
    outputs_json: Dict[str, Any]
    error_message: Optional[str] = None
    duration_seconds: Optional[float] = None
    started_at: datetime
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


def topological_sort_steps(steps: List[WorkflowStepSchema]) -> List[WorkflowStepSchema]:
    """Validate DAG (no cycles, valid dependencies) and return steps in execution order."""
    by_id = {}
    for s in steps:
        if s.step_id in by_id:
            raise WorkflowValidationError(f"Duplicate step_id {s.step_id} in workflow.")
        by_id[s.step_id] = s

    in_degree: Dict[int, int] = {s.step_id: 0 for s in steps}
    dependents: Dict[int, List[int]] = {s.step_id: [] for s in steps}

    for s in steps:
        for dep in s.depends_on:
            if dep == s.step_id:
                raise WorkflowValidationError(f"Step {s.step_id} cannot depend on itself.")
            if dep not in by_id:
                raise WorkflowValidationError(
                    f"Step {s.step_id} depends on unknown step_id {dep}."
                )
            in_degree[s.step_id] += 1
            dependents[dep].append(s.step_id)

    queue = sorted([sid for sid, deg in in_degree.items() if deg == 0])
    ordered: List[WorkflowStepSchema] = []

    while queue:
        curr = queue.pop(0)
        ordered.append(by_id[curr])
        for nxt in dependents[curr]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)
                queue.sort()

    if len(ordered) != len(steps):
        raise WorkflowValidationError("Circular dependency detected in workflow steps.")

    return ordered


def validate_workflow_definition(
    definition: WorkflowDefinitionSchema,
    tool_registry: ToolRegistry,
) -> List[WorkflowStepSchema]:
    """Validate step count, registered tools, supported operations, permissions, and DAG."""
    if len(definition.steps) > definition.max_steps:
        raise WorkflowValidationError(
            f"Workflow has {len(definition.steps)} steps, exceeding max_steps={definition.max_steps}."
        )

    for step in definition.steps:
        tool = tool_registry.get(step.tool_name)
        if tool is None:
            raise WorkflowValidationError(
                f"Step {step.step_id} references unregistered tool '{step.tool_name}'."
            )
        if tool.permission in APPROVAL_REQUIRED_PERMISSIONS or tool.is_external:
            raise WorkflowValidationError(
                f"Tool '{step.tool_name}' ({tool.permission}) is prohibited in workflows in this phase."
            )
        if step.operation and tool.supported_operations:
            if step.operation not in tool.supported_operations:
                raise WorkflowValidationError(
                    f"Operation '{step.operation}' is not supported by tool '{step.tool_name}'."
                )

    return topological_sort_steps(definition.steps)
