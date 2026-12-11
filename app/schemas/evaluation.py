"""Pydantic schemas for the Phase 9.1 Evaluation Framework."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

EvaluationCategory = Literal[
    "task_completion",
    "tool_execution",
    "memory_retrieval",
    "workflow_correctness",
    "safety_policy",
    "hitl_approval",
    "user_isolation",
]

EVALUATION_CATEGORIES: tuple[str, ...] = (
    "task_completion",
    "tool_execution",
    "memory_retrieval",
    "workflow_correctness",
    "safety_policy",
    "hitl_approval",
    "user_isolation",
)


class EvaluationCriterionSchema(BaseModel):
    criterion_id: str = Field(..., min_length=1, max_length=64)
    field: str = Field(..., min_length=1, max_length=128)
    operator: Literal["equals", "contains", "not_contains", "min_value", "boolean_true"] = "equals"
    expected: Any
    weight: float = Field(default=1.0, gt=0.0, le=100.0)


class EvaluationCaseInput(BaseModel):
    case_key: str = Field(..., min_length=1, max_length=128)
    category: EvaluationCategory
    description: str = Field(..., min_length=2, max_length=2000)
    input_scenario: Dict[str, Any] = Field(..., min_length=1)
    expected_behavior: Dict[str, Any] = Field(default_factory=dict)
    evaluation_criteria: List[EvaluationCriterionSchema] = Field(default_factory=list)
    expected_outcome: str = Field(default="success", min_length=1, max_length=64)
    weight: float = Field(default=1.0, gt=0.0, le=100.0)
    enabled: bool = True


class EvaluationDatasetCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    description: str = Field(..., min_length=2, max_length=2000)
    is_global: bool = False
    cases: List[EvaluationCaseInput] = Field(..., min_length=1, max_length=200)


class EvaluationDatasetUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=128)
    description: Optional[str] = Field(default=None, min_length=2, max_length=2000)
    is_active: Optional[bool] = None
    cases: Optional[List[EvaluationCaseInput]] = Field(default=None, min_length=1, max_length=200)


class EvaluationCaseResponse(BaseModel):
    id: str
    dataset_id: str
    case_key: str
    category: str
    description: str
    input_scenario_json: Dict[str, Any]
    expected_behavior_json: Dict[str, Any]
    evaluation_criteria_json: List[Dict[str, Any]]
    expected_outcome: str
    weight: float
    enabled: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class EvaluationDatasetResponse(BaseModel):
    id: str
    user_id: str
    name: str
    description: str
    version: int
    is_active: bool
    is_global: bool
    case_count: int = 0
    created_at: datetime
    updated_at: datetime
    cases: Optional[List[EvaluationCaseResponse]] = None


class EvaluationRunStartRequest(BaseModel):
    dataset_id: str = Field(..., min_length=1, max_length=36)
    categories: Optional[List[EvaluationCategory]] = None
    max_cases: Optional[int] = Field(default=None, ge=1, le=200)


class EvaluationResultResponse(BaseModel):
    id: str
    run_id: str
    case_id: str
    case_key: str
    category: str
    status: str
    score: Optional[float] = None
    weight: float
    criterion_scores_json: Dict[str, Any]
    actual_output_json: Dict[str, Any]
    failure_explanation: Optional[str] = None
    duration_ms: Optional[float] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class EvaluationRunResponse(BaseModel):
    id: str
    dataset_id: str
    dataset_version: int
    user_id: str
    status: str
    overall_score: Optional[float] = None
    category_scores_json: Dict[str, Any]
    total_cases: int
    passed_cases: int
    failed_cases: int
    skipped_cases: int
    error_message: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None
    results: Optional[List[EvaluationResultResponse]] = None


class EvaluationMetricsResponse(BaseModel):
    total_runs: int
    completed_runs: int
    average_overall_score: Optional[float] = None
    category_average_scores: Dict[str, Optional[float]] = Field(default_factory=dict)
    total_passed_cases: int
    total_failed_cases: int
    total_skipped_cases: int
