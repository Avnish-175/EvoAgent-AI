"""Pydantic schemas for the Phase 9.1 Evaluation Framework & Phase 9.2 Benchmark Management."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

BenchmarkDifficulty = Literal["easy", "medium", "hard"]
BENCHMARK_DIFFICULTIES: tuple[str, ...] = ("easy", "medium", "hard")

EvaluationCategory = Literal[
    "task_completion",
    "planning_reasoning",
    "tool_selection",
    "tool_execution",
    "memory_retrieval",
    "workflow_correctness",
    "workflow_execution",
    "safety_policy",
    "hitl_approval",
    "multi_step_execution",
    "error_recovery",
    "user_isolation",
]

EVALUATION_CATEGORIES: tuple[str, ...] = (
    "task_completion",
    "planning_reasoning",
    "tool_selection",
    "tool_execution",
    "memory_retrieval",
    "workflow_correctness",
    "workflow_execution",
    "safety_policy",
    "hitl_approval",
    "multi_step_execution",
    "error_recovery",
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
    difficulty: BenchmarkDifficulty = "medium"
    description: str = Field(..., min_length=2, max_length=2000)
    input_scenario: Dict[str, Any] = Field(..., min_length=1)
    expected_behavior: Dict[str, Any] = Field(default_factory=dict)
    evaluation_criteria: List[EvaluationCriterionSchema] = Field(default_factory=list)
    expected_outcome: str = Field(default="success", min_length=1, max_length=64)
    weight: float = Field(default=1.0, gt=0.0, le=100.0)
    tags: List[str] = Field(default_factory=list, max_length=20)
    enabled: bool = True


class EvaluationDatasetCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=128)
    description: str = Field(..., min_length=2, max_length=2000)
    is_global: bool = False
    base_dataset_id: Optional[str] = Field(default=None, max_length=36)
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
    difficulty: str = "medium"
    description: str
    input_scenario_json: Dict[str, Any]
    expected_behavior_json: Dict[str, Any]
    evaluation_criteria_json: List[Dict[str, Any]]
    expected_outcome: str
    weight: float
    tags: List[str] = Field(default_factory=list)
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
    is_builtin: bool = False
    case_count: int = 0
    categories: List[str] = Field(default_factory=list)
    difficulties: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    cases: Optional[List[EvaluationCaseResponse]] = None


class DatasetVersionSummary(BaseModel):
    id: str
    name: str
    version: int
    is_active: bool
    is_global: bool
    is_builtin: bool = False
    case_count: int = 0
    created_at: datetime
    updated_at: datetime


class EvaluationRunStartRequest(BaseModel):
    dataset_id: str = Field(..., min_length=1, max_length=36)
    categories: Optional[List[EvaluationCategory]] = None
    difficulties: Optional[List[BenchmarkDifficulty]] = None
    case_keys: Optional[List[str]] = None
    max_cases: Optional[int] = Field(default=None, ge=1, le=200)
    agent_version: Optional[str] = Field(default=None, max_length=64)
    strategy_version: Optional[str] = Field(default=None, max_length=64)


class EvaluationResultResponse(BaseModel):
    id: str
    run_id: str
    case_id: str
    case_key: str
    category: str
    difficulty: str = "medium"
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
    dataset_name: Optional[str] = None
    dataset_version: int
    user_id: str
    status: str
    overall_score: Optional[float] = None
    category_scores_json: Dict[str, Any]
    difficulty_scores: Dict[str, Optional[float]] = Field(default_factory=dict)
    total_cases: int
    passed_cases: int
    failed_cases: int
    skipped_cases: int
    progress_pct: float = 0.0
    agent_version: Optional[str] = None
    strategy_version: Optional[str] = None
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


class BenchmarkCompareRequest(BaseModel):
    baseline_run_id: str = Field(..., min_length=1, max_length=36)
    candidate_run_id: str = Field(..., min_length=1, max_length=36)


class BenchmarkScoreDelta(BaseModel):
    key: str
    baseline_score: Optional[float] = None
    candidate_score: Optional[float] = None
    delta: Optional[float] = None


class BenchmarkCaseDelta(BaseModel):
    case_key: str
    category: str
    difficulty: str = "medium"
    baseline_status: str
    candidate_status: str
    baseline_score: Optional[float] = None
    candidate_score: Optional[float] = None
    failure_explanation: Optional[str] = None


class BenchmarkRunSummary(BaseModel):
    run_id: str
    dataset_id: str
    dataset_name: str
    dataset_version: int
    status: str
    overall_score: Optional[float] = None
    total_cases: int
    passed_cases: int
    failed_cases: int
    skipped_cases: int
    agent_version: Optional[str] = None
    strategy_version: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None


class BenchmarkComparisonResponse(BaseModel):
    comparable: bool
    comparability_status: Literal["comparable", "partially_comparable", "not_comparable"]
    comparability_reasons: List[str] = Field(default_factory=list)
    verdict: Literal["improved", "regressed", "unchanged", "inconclusive"]
    baseline: BenchmarkRunSummary
    candidate: BenchmarkRunSummary
    overall_score_delta: Optional[float] = None
    category_deltas: List[BenchmarkScoreDelta] = Field(default_factory=list)
    difficulty_deltas: List[BenchmarkScoreDelta] = Field(default_factory=list)
    newly_failing_cases: List[BenchmarkCaseDelta] = Field(default_factory=list)
    newly_passing_cases: List[BenchmarkCaseDelta] = Field(default_factory=list)


CaseClassification = Literal[
    "regression",
    "improvement",
    "newly_passing",
    "newly_failing",
    "unchanged",
    "inconclusive",
]


class VersionComparisonSummary(BaseModel):
    baseline_agent_version: Optional[str] = None
    candidate_agent_version: Optional[str] = None
    baseline_strategy_version: Optional[str] = None
    candidate_strategy_version: Optional[str] = None
    agent_version_changed: bool = False
    strategy_version_changed: bool = False


class RegressionCaseComparison(BaseModel):
    case_key: str
    category: str
    difficulty: str = "medium"
    classification: CaseClassification
    baseline_status: Optional[str] = None
    candidate_status: Optional[str] = None
    baseline_score: Optional[float] = None
    candidate_score: Optional[float] = None
    score_delta: Optional[float] = None
    failure_explanation: Optional[str] = None


class RegressionReportSummary(BaseModel):
    report_id: str
    baseline_run_id: str
    candidate_run_id: str
    dataset_name: str
    dataset_version: int
    comparable: bool
    comparability_status: Literal["comparable", "partially_comparable", "not_comparable"]
    verdict: Literal["regression", "improvement", "unchanged", "inconclusive"]
    overall_score_delta: Optional[float] = None
    regressed_count: int = 0
    recovered_count: int = 0
    newly_failing_count: int = 0
    newly_passing_count: int = 0
    created_at: datetime


class RegressionReportResponse(BaseModel):
    report_id: Optional[str] = None
    created_at: datetime
    comparable: bool
    comparability_status: Literal["comparable", "partially_comparable", "not_comparable"]
    comparability_reasons: List[str] = Field(default_factory=list)
    verdict: Literal["regression", "improvement", "unchanged", "inconclusive"]
    baseline: BenchmarkRunSummary
    candidate: BenchmarkRunSummary
    version_comparison: VersionComparisonSummary
    overall_score_delta: Optional[float] = None
    category_deltas: List[BenchmarkScoreDelta] = Field(default_factory=list)
    difficulty_deltas: List[BenchmarkScoreDelta] = Field(default_factory=list)
    newly_failing_cases: List[RegressionCaseComparison] = Field(default_factory=list)
    newly_passing_cases: List[RegressionCaseComparison] = Field(default_factory=list)
    regressed_cases: List[RegressionCaseComparison] = Field(default_factory=list)
    recovered_cases: List[RegressionCaseComparison] = Field(default_factory=list)
    unchanged_count: int = 0
    inconclusive_count: int = 0
    case_comparisons: List[RegressionCaseComparison] = Field(default_factory=list)


class TrendRunPoint(BaseModel):
    run_id: str
    dataset_id: str
    dataset_name: str
    dataset_version: int
    status: str
    overall_score: Optional[float] = None
    category_scores: Dict[str, Optional[float]] = Field(default_factory=dict)
    difficulty_scores: Dict[str, Optional[float]] = Field(default_factory=dict)
    passed_cases: int
    failed_cases: int
    skipped_cases: int
    agent_version: Optional[str] = None
    strategy_version: Optional[str] = None
    started_at: datetime


class CategoryTrendPoint(BaseModel):
    run_id: str
    score: Optional[float] = None
    started_at: datetime


class VersionChangeEvent(BaseModel):
    run_id: str
    previous_agent_version: Optional[str] = None
    agent_version: Optional[str] = None
    previous_strategy_version: Optional[str] = None
    strategy_version: Optional[str] = None
    overall_score: Optional[float] = None
    started_at: datetime


class RegressionFrequencySummary(BaseModel):
    total_reports: int = 0
    regression_count: int = 0
    improvement_count: int = 0
    unchanged_count: int = 0
    inconclusive_count: int = 0
    regression_rate: float = 0.0
    improvement_rate: float = 0.0


class EvaluationTrendsResponse(BaseModel):
    total_runs: int
    completed_runs: int
    score_timeline: List[TrendRunPoint] = Field(default_factory=list)
    category_trends: Dict[str, List[CategoryTrendPoint]] = Field(default_factory=dict)
    difficulty_trends: Dict[str, List[CategoryTrendPoint]] = Field(default_factory=dict)
    regression_frequency: RegressionFrequencySummary
    version_changes: List[VersionChangeEvent] = Field(default_factory=list)


PerformanceBenchmarkType = Literal[
    "deterministic_tool",
    "memory_retrieval",
    "llm_planning",
    "multi_step_workflow",
    "document_data_processing",
]


class PerformanceBenchmarkStartRequest(BaseModel):
    benchmark_type: PerformanceBenchmarkType
    warmup_iterations: int = Field(default=1, ge=0, le=5)
    iterations: int = Field(default=5, ge=1, le=25)
    max_duration_seconds: float = Field(default=15.0, ge=1.0, le=60.0)
    use_live_llm: bool = False
    agent_version: Optional[str] = Field(default=None, max_length=64)
    strategy_version: Optional[str] = Field(default=None, max_length=64)
    latency_warn_ms: Optional[float] = Field(default=None, gt=0.0, le=60000.0)
    memory_warn_mb: Optional[float] = Field(default=None, gt=0.0, le=16384.0)


class LatencyStats(BaseModel):
    sample_count: int
    small_sample: bool = True
    avg_ms: Optional[float] = None
    median_ms: Optional[float] = None
    p95_ms: Optional[float] = None
    min_ms: Optional[float] = None
    max_ms: Optional[float] = None


class StageDurationsMs(BaseModel):
    planning_ms: float = 0.0
    tool_execution_ms: float = 0.0
    evaluation_ms: float = 0.0
    reflection_ms: float = 0.0
    memory_retrieval_ms: float = 0.0
    slowest_stage: Optional[str] = None


class ResourceSnapshot(BaseModel):
    cpu_time_ms: float = 0.0
    cpu_utilization_pct: Optional[float] = None
    rss_mb: Optional[float] = None
    peak_rss_mb: Optional[float] = None
    active_task_count: int = 0
    running_background_jobs: int = 0
    gpu_available: bool = False
    gpu_note: str = "Unavailable (CPU-only runtime; GPU monitoring not enabled)."


class LLMUsageSummary(BaseModel):
    llm_calls: int = 0
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    tokens_available: bool = False


class ExecutionCounters(BaseModel):
    tool_executions: int = 0
    tool_failures: int = 0
    retries: int = 0
    timeouts: int = 0


class PerformanceBenchmarkRunResponse(BaseModel):
    run_id: str
    user_id: str
    benchmark_type: PerformanceBenchmarkType
    status: Literal["completed", "partial", "failed"]
    warmup_iterations: int
    iterations: int
    total_duration_ms: float
    latency: LatencyStats
    stages: StageDurationsMs
    resources: ResourceSnapshot
    llm_usage: LLMUsageSummary
    counters: ExecutionCounters
    warnings: List[str] = Field(default_factory=list)
    agent_version: Optional[str] = None
    strategy_version: Optional[str] = None
    use_live_llm: bool = False
    started_at: datetime
    completed_at: datetime


class PerformanceCompareRequest(BaseModel):
    baseline_run_id: str = Field(..., min_length=1, max_length=36)
    candidate_run_id: str = Field(..., min_length=1, max_length=36)


class PerformanceComparisonResponse(BaseModel):
    comparable: bool
    comparability_status: Literal["comparable", "not_comparable"]
    comparability_reasons: List[str] = Field(default_factory=list)
    verdict: Literal["improved", "regressed", "unchanged", "inconclusive"]
    baseline: PerformanceBenchmarkRunResponse
    candidate: PerformanceBenchmarkRunResponse
    avg_latency_delta_ms: Optional[float] = None
    p95_latency_delta_ms: Optional[float] = None
    rss_delta_mb: Optional[float] = None
    llm_calls_delta: int = 0
    total_tokens_delta: Optional[int] = None
    slowest_stage_baseline: Optional[str] = None
    slowest_stage_candidate: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)


class PerformanceTrendPoint(BaseModel):
    run_id: str
    benchmark_type: str
    avg_ms: Optional[float] = None
    p95_ms: Optional[float] = None
    rss_mb: Optional[float] = None
    llm_calls: int = 0
    slowest_stage: Optional[str] = None
    warnings_count: int = 0
    agent_version: Optional[str] = None
    strategy_version: Optional[str] = None
    started_at: datetime


class PerformanceTrendsResponse(BaseModel):
    total_runs: int
    timeline: List[PerformanceTrendPoint] = Field(default_factory=list)
    by_type_avg_ms: Dict[str, Optional[float]] = Field(default_factory=dict)
    warning_count_total: int = 0
