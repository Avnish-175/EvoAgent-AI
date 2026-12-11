"""Phase 9.1 & 9.2 modular evaluation and benchmark framework components."""

from app.evaluation.benchmark_datasets import ensure_builtin_benchmarks
from app.evaluation.benchmark_service import BenchmarkService, extract_run_meta
from app.evaluation.dataset_service import (
    EvaluationAccessDeniedError,
    EvaluationDatasetNotFoundError,
    EvaluationDatasetService,
    EvaluationValidationError,
    extract_case_meta,
    is_builtin_dataset,
)
from app.evaluation.engine import EvaluationEngine
from app.evaluation.performance_service import PerformanceBenchmarkService, PerformanceRunNotFoundError
from app.evaluation.report_service import EvaluationReportService, EvaluationRunNotFoundError
from app.evaluation.regression_service import RegressionReportNotFoundError, RegressionService
from app.evaluation.runner import EvaluationConflictError, EvaluationRunner
from app.evaluation.scorer import CaseScoreOutcome, EvaluationScorer

__all__ = [
    "BenchmarkService",
    "CaseScoreOutcome",
    "EvaluationAccessDeniedError",
    "EvaluationConflictError",
    "EvaluationDatasetNotFoundError",
    "EvaluationDatasetService",
    "EvaluationEngine",
    "EvaluationReportService",
    "EvaluationRunNotFoundError",
    "EvaluationRunner",
    "EvaluationScorer",
    "EvaluationValidationError",
    "PerformanceBenchmarkService",
    "PerformanceRunNotFoundError",
    "RegressionReportNotFoundError",
    "RegressionService",
    "ensure_builtin_benchmarks",
    "extract_case_meta",
    "extract_run_meta",
    "is_builtin_dataset",
]
