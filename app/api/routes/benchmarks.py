"""Authenticated, RBAC-protected Benchmark Dataset Management endpoints (Phase 9.2)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import (
    get_benchmark_service,
    get_evaluation_dataset_service,
    get_evaluation_report_service,
    get_evaluation_runner,
    get_performance_benchmark_service,
    get_regression_service,
    require_operator,
)
from app.api.routes.evaluations import _to_dataset_response, _to_run_response
from app.db.models import UserModel
from app.evaluation import (
    BenchmarkService,
    EvaluationAccessDeniedError,
    EvaluationConflictError,
    EvaluationDatasetNotFoundError,
    EvaluationDatasetService,
    EvaluationReportService,
    EvaluationRunNotFoundError,
    EvaluationRunner,
    EvaluationValidationError,
    PerformanceBenchmarkService,
    PerformanceRunNotFoundError,
    RegressionService,
)
from app.schemas.evaluation import (
    BenchmarkCompareRequest,
    DatasetVersionSummary,
    EvaluationDatasetCreateRequest,
    EvaluationDatasetResponse,
    EvaluationRunResponse,
    EvaluationRunStartRequest,
    PerformanceBenchmarkRunResponse,
    PerformanceBenchmarkStartRequest,
    PerformanceCompareRequest,
    PerformanceComparisonResponse,
    PerformanceTrendsResponse,
    RegressionReportResponse,
)

router = APIRouter(prefix="/benchmarks", tags=["benchmarks"])


@router.get("/datasets", response_model=List[EvaluationDatasetResponse])
def list_benchmark_datasets(
    dataset_type: Optional[str] = Query(default=None, pattern="^(builtin|custom)$"),
    include_inactive: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(require_operator),
    benchmark_service: BenchmarkService = Depends(get_benchmark_service),
) -> List[EvaluationDatasetResponse]:
    """List built-in and custom benchmark datasets visible to the authenticated operator/admin."""
    datasets = benchmark_service.list_datasets(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
        include_inactive=include_inactive,
        dataset_type=dataset_type,
    )
    return [_to_dataset_response(ds) for ds in datasets]


@router.get("/datasets/{dataset_id}", response_model=EvaluationDatasetResponse)
def get_benchmark_dataset(
    dataset_id: str,
    current_user: UserModel = Depends(require_operator),
    dataset_service: EvaluationDatasetService = Depends(get_evaluation_dataset_service),
) -> EvaluationDatasetResponse:
    """View benchmark dataset details, metadata, and case-level definitions."""
    try:
        ds, cases = dataset_service.get_dataset(dataset_id=dataset_id, user_id=current_user.id)
    except EvaluationDatasetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvaluationAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return _to_dataset_response(ds, cases)


@router.post("/datasets", response_model=EvaluationDatasetResponse, status_code=status.HTTP_201_CREATED)
def create_benchmark_dataset(
    payload: EvaluationDatasetCreateRequest,
    current_user: UserModel = Depends(require_operator),
    dataset_service: EvaluationDatasetService = Depends(get_evaluation_dataset_service),
) -> EvaluationDatasetResponse:
    """Create a custom benchmark dataset or a new immutable version of an existing custom dataset."""
    try:
        ds = dataset_service.create_dataset(
            user_id=current_user.id,
            payload=payload,
            is_admin=(current_user.role == "admin"),
        )
    except EvaluationDatasetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvaluationAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except EvaluationValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return _to_dataset_response(ds, ds.cases)


@router.get("/datasets/{dataset_id}/versions", response_model=List[DatasetVersionSummary])
def list_benchmark_dataset_versions(
    dataset_id: str,
    current_user: UserModel = Depends(require_operator),
    benchmark_service: BenchmarkService = Depends(get_benchmark_service),
) -> List[DatasetVersionSummary]:
    """Inspect immutable version history for a benchmark dataset."""
    try:
        return benchmark_service.get_dataset_versions(dataset_id=dataset_id, user_id=current_user.id)
    except EvaluationDatasetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvaluationAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/runs", response_model=EvaluationRunResponse, status_code=status.HTTP_201_CREATED)
def start_benchmark_run(
    payload: EvaluationRunStartRequest,
    current_user: UserModel = Depends(require_operator),
    runner: EvaluationRunner = Depends(get_evaluation_runner),
) -> EvaluationRunResponse:
    """Run a benchmark dataset with optional category, difficulty, and case filters."""
    try:
        run = runner.start_run(
            dataset_id=payload.dataset_id,
            user_id=current_user.id,
            categories=list(payload.categories) if payload.categories else None,
            difficulties=list(payload.difficulties) if payload.difficulties else None,
            case_keys=list(payload.case_keys) if payload.case_keys else None,
            max_cases=payload.max_cases,
            agent_version=payload.agent_version,
            strategy_version=payload.strategy_version,
        )
    except EvaluationDatasetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvaluationAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except EvaluationConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _to_run_response(run, run.results)


@router.get("/runs", response_model=List[EvaluationRunResponse])
def list_benchmark_runs(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(require_operator),
    report_service: EvaluationReportService = Depends(get_evaluation_report_service),
) -> List[EvaluationRunResponse]:
    """List benchmark runs owned by the authenticated operator/admin."""
    runs = report_service.list_runs(user_id=current_user.id, limit=limit, offset=offset)
    return [_to_run_response(r) for r in runs]


@router.get("/runs/{run_id}", response_model=EvaluationRunResponse)
def get_benchmark_run_status(
    run_id: str,
    current_user: UserModel = Depends(require_operator),
    report_service: EvaluationReportService = Depends(get_evaluation_report_service),
) -> EvaluationRunResponse:
    """Check benchmark execution status, progress, difficulty scores, and per-case results."""
    try:
        run, results = report_service.get_run_details(run_id=run_id, user_id=current_user.id)
    except EvaluationRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/performance/runs",
    response_model=PerformanceBenchmarkRunResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_performance_benchmark(
    payload: PerformanceBenchmarkStartRequest,
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> PerformanceBenchmarkRunResponse:
    """Run a bounded performance & resource benchmark."""
    return perf_service.run_benchmark(user_id=current_user.id, payload=payload)


@router.get("/performance/runs", response_model=List[PerformanceBenchmarkRunResponse])
def list_performance_benchmarks(
    benchmark_type: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> List[PerformanceBenchmarkRunResponse]:
    """List performance benchmark runs owned by the authenticated operator/admin."""
    return perf_service.list_runs(
        user_id=current_user.id,
        benchmark_type=benchmark_type,
        limit=limit,
        offset=offset,
    )


@router.get("/performance/runs/{run_id}", response_model=PerformanceBenchmarkRunResponse)
def get_performance_benchmark(
    run_id: str,
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> PerformanceBenchmarkRunResponse:
    """Retrieve detailed latency, stage, resource, and LLM usage metrics for a performance benchmark run."""
    try:
        return perf_service.get_run(run_id=run_id, user_id=current_user.id)
    except PerformanceRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/performance/compare", response_model=PerformanceComparisonResponse)
def compare_performance_benchmarks(
    payload: PerformanceCompareRequest,
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> PerformanceComparisonResponse:
    """Compare two compatible performance benchmark runs."""
    try:
        return perf_service.compare_runs(
            baseline_run_id=payload.baseline_run_id,
            candidate_run_id=payload.candidate_run_id,
            user_id=current_user.id,
        )
    except PerformanceRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/performance/trends", response_model=PerformanceTrendsResponse)
def get_performance_trends(
    benchmark_type: Optional[str] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> PerformanceTrendsResponse:
    """View bounded historical performance trends across runs."""
    return perf_service.get_trends(
        user_id=current_user.id,
        benchmark_type=benchmark_type,
        limit=limit,
    )
    return _to_run_response(run, results)


@router.post("/compare", response_model=RegressionReportResponse)
def compare_benchmark_runs(
    payload: BenchmarkCompareRequest,
    current_user: UserModel = Depends(require_operator),
    regression_service: RegressionService = Depends(get_regression_service),
) -> RegressionReportResponse:
    """Compare two benchmark runs, classify regressions/improvements, and persist a regression report."""
    try:
        return regression_service.compare_runs(
            baseline_run_id=payload.baseline_run_id,
            candidate_run_id=payload.candidate_run_id,
            user_id=current_user.id,
            persist=True,
        )
    except EvaluationRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/performance/runs",
    response_model=PerformanceBenchmarkRunResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_performance_benchmark(
    payload: PerformanceBenchmarkStartRequest,
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> PerformanceBenchmarkRunResponse:
    """Run a bounded performance & resource benchmark."""
    return perf_service.run_benchmark(user_id=current_user.id, payload=payload)


@router.get("/performance/runs", response_model=List[PerformanceBenchmarkRunResponse])
def list_performance_benchmarks(
    benchmark_type: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> List[PerformanceBenchmarkRunResponse]:
    """List performance benchmark runs owned by the authenticated operator/admin."""
    return perf_service.list_runs(
        user_id=current_user.id,
        benchmark_type=benchmark_type,
        limit=limit,
        offset=offset,
    )


@router.get("/performance/runs/{run_id}", response_model=PerformanceBenchmarkRunResponse)
def get_performance_benchmark(
    run_id: str,
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> PerformanceBenchmarkRunResponse:
    """Retrieve detailed latency, stage, resource, and LLM usage metrics for a performance benchmark run."""
    try:
        return perf_service.get_run(run_id=run_id, user_id=current_user.id)
    except PerformanceRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/performance/compare", response_model=PerformanceComparisonResponse)
def compare_performance_benchmarks(
    payload: PerformanceCompareRequest,
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> PerformanceComparisonResponse:
    """Compare two compatible performance benchmark runs."""
    try:
        return perf_service.compare_runs(
            baseline_run_id=payload.baseline_run_id,
            candidate_run_id=payload.candidate_run_id,
            user_id=current_user.id,
        )
    except PerformanceRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/performance/trends", response_model=PerformanceTrendsResponse)
def get_performance_trends(
    benchmark_type: Optional[str] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: UserModel = Depends(require_operator),
    perf_service: PerformanceBenchmarkService = Depends(get_performance_benchmark_service),
) -> PerformanceTrendsResponse:
    """View bounded historical performance trends across runs."""
    return perf_service.get_trends(
        user_id=current_user.id,
        benchmark_type=benchmark_type,
        limit=limit,
    )
