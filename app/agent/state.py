"""Structured state and step models for the LangGraph agent orchestrator."""

from typing import Any, Dict, List, Literal, Optional, TypedDict

from pydantic import BaseModel, Field


class PlanStep(BaseModel):
    """A single structured step produced by the TaskPlanner."""

    step_id: int
    description: str
    objective: Optional[str] = None
    action_type: Literal["reasoning", "tool"] = "reasoning"
    tool_name: Optional[str] = None
    tool_params: Dict[str, Any] = Field(default_factory=dict)
    depends_on: List[int] = Field(default_factory=list)
    required: bool = True


class StepExecutionRecord(BaseModel):
    """Outcome of executing a single PlanStep."""

    step_id: int
    description: str
    action_type: str
    tool_name: Optional[str] = None
    success: bool
    output: Any = None
    error: Optional[str] = None
    requires_approval: bool = False
    skipped: bool = False
    duration_ms: Optional[float] = None


class EvaluationResult(BaseModel):
    """Structured result from the ResultEvaluator."""

    task_succeeded: bool
    confidence: float = Field(ge=0.0, le=1.0)
    objective_coverage: float = Field(default=1.0, ge=0.0, le=1.0)
    recommended_action: Literal["complete", "retry", "clarify", "stop"] = "complete"
    memory_relevance_note: Optional[str] = None
    summary: str
    issues: List[str] = Field(default_factory=list)


class ReflectionResult(BaseModel):
    """Structured reflection output for logging and future learning phases."""

    what_worked: List[str] = Field(default_factory=list)
    what_failed: List[str] = Field(default_factory=list)
    improvement_notes: List[str] = Field(default_factory=list)


class AgentGraphState(TypedDict, total=False):
    """LangGraph state dictionary passed across orchestration nodes."""

    task_id: str
    user_id: Optional[str]
    session_id: str
    goal: str
    conversation_context: List[Dict[str, str]]
    available_tools: List[Dict[str, Any]]
    max_plan_steps: int
    approved_external_tools: bool
    memory_context: Dict[str, Any]
    reused_procedure_keys: List[str]

    # Outputs populated by graph nodes
    plan: List[Dict[str, Any]]
    step_results: List[Dict[str, Any]]
    final_response: str
    evaluation: Dict[str, Any]
    reflection: Dict[str, Any]
    execution_logs: List[Dict[str, Any]]
    status: str  # running | completed | failed | awaiting_approval
    pending_approval_step: Optional[Dict[str, Any]]
    error_message: Optional[str]

    # Phase 7.2 runtime metrics
    llm_calls: int
    planning_attempts: int
    evaluation_attempts: int
    memory_retrieval_count: int

    # Phase 10 adaptive planning rationale
    planning_rationale: Dict[str, Any]
