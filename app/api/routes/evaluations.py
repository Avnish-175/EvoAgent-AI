"""Authenticated, RBAC-protected Evaluation Framework endpoints."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import (
    get_evaluation_dataset_service,
    get_evaluation_report_service,
    get_evaluation_runner,
    get_regression_service,
    require_operator,
)
from app.db.models import EvaluationCaseModel, EvaluationDatasetModel, EvaluationRunModel, UserModel
from app.evaluation import (
    EvaluationAccessDeniedError,
    EvaluationConflictError,
    EvaluationDatasetNotFoundError,
    EvaluationDatasetService,
    EvaluationReportService,
    EvaluationRunNotFoundError,
    EvaluationRunner,
    EvaluationValidationError,
    RegressionReportNotFoundError,
    RegressionService,
    extract_case_meta,
    extract_run_meta,
    is_builtin_dataset,
)
from app.schemas.evaluation import (
    BenchmarkCompareRequest,
    EvaluationCaseResponse,
    EvaluationDatasetCreateRequest,
    EvaluationDatasetResponse,
    EvaluationDatasetUpdateRequest,
    EvaluationMetricsResponse,
    EvaluationResultResponse,
    EvaluationRunResponse,
    EvaluationRunStartRequest,
    EvaluationTrendsResponse,
    RegressionReportResponse,
    RegressionReportSummary,
)

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


def _to_case_response(c: EvaluationCaseModel) -> EvaluationCaseResponse:
    difficulty, tags = extract_case_meta(c)
    return EvaluationCaseResponse(
        id=c.id,
        dataset_id=c.dataset_id,
        case_key=c.case_key,
        category=c.category,
        difficulty=difficulty,
        description=c.description,
        input_scenario_json=c.input_scenario_json,
        expected_behavior_json=c.expected_behavior_json,
        evaluation_criteria_json=c.evaluation_criteria_json,
        expected_outcome=c.expected_outcome,
        weight=c.weight,
        tags=tags,
        enabled=c.enabled,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


def _to_dataset_response(ds: EvaluationDatasetModel, cases=None) -> EvaluationDatasetResponse:
    case_list = cases if cases is not None else (ds.cases or [])
    categories = sorted({c.category for c in case_list})
    difficulties = sorted({extract_case_meta(c)[0] for c in case_list})
    return EvaluationDatasetResponse(
        id=ds.id,
        user_id=ds.user_id,
        name=ds.name,
        description=ds.description,
        version=ds.version,
        is_active=ds.is_active,
        is_global=ds.is_global,
        is_builtin=is_builtin_dataset(ds),
        case_count=len(case_list),
        categories=categories,
        difficulties=difficulties,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
        cases=[_to_case_response(c) for c in cases] if cases is not None else None,
    )


def _to_run_response(run: EvaluationRunModel, results=None) -> EvaluationRunResponse:
    cat_scores, diff_scores, agent_v, strat_v = extract_run_meta(run)
    done_count = run.passed_cases + run.failed_cases + run.skipped_cases
    progress_pct = round((done_count / run.total_cases) * 100.0, 1) if run.total_cases > 0 else 100.0
    case_diff_map = {}
    if run.dataset and run.dataset.cases:
        case_diff_map = {c.id: extract_case_meta(c)[0] for c in run.dataset.cases}
    return EvaluationRunResponse(
        id=run.id,
        dataset_id=run.dataset_id,
        dataset_name=run.dataset.name if run.dataset else None,
        dataset_version=run.dataset_version,
        user_id=run.user_id,
        status=run.status,
        overall_score=run.overall_score,
        category_scores_json=cat_scores,
        difficulty_scores=diff_scores,
        total_cases=run.total_cases,
        passed_cases=run.passed_cases,
        failed_cases=run.failed_cases,
        skipped_cases=run.skipped_cases,
        progress_pct=progress_pct,
        agent_version=agent_v,
        strategy_version=strat_v,
        error_message=run.error_message,
        started_at=run.started_at,
        completed_at=run.completed_at,
        results=[
            EvaluationResultResponse(
                id=r.id,
                run_id=r.run_id,
                case_id=r.case_id,
                case_key=r.case_key,
                category=r.category,
                difficulty=case_diff_map.get(r.case_id, "medium"),
                status=r.status,
                score=r.score,
                weight=r.weight,
                criterion_scores_json=r.criterion_scores_json,
                actual_output_json=r.actual_output_json,
                failure_explanation=r.failure_explanation,
                duration_ms=r.duration_ms,
                created_at=r.created_at,
            )
            for r in results
        ]
        if results is not None
        else None,
    )


@router.get("/datasets", response_model=List[EvaluationDatasetResponse])
def list_datasets(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(require_operator),
    dataset_service: EvaluationDatasetService = Depends(get_evaluation_dataset_service),
) -> List[EvaluationDatasetResponse]:
    """List evaluation datasets visible to the authenticated operator/admin."""
    datasets = dataset_service.list_datasets(user_id=current_user.id, limit=limit, offset=offset)
    return [_to_dataset_response(ds) for ds in datasets]


@router.get("/datasets/{dataset_id}", response_model=EvaluationDatasetResponse)
def get_dataset(
    dataset_id: str,
    current_user: UserModel = Depends(require_operator),
    dataset_service: EvaluationDatasetService = Depends(get_evaluation_dataset_service),
) -> EvaluationDatasetResponse:
    """Retrieve a dataset and its evaluation cases."""
    try:
        ds, cases = dataset_service.get_dataset(dataset_id=dataset_id, user_id=current_user.id)
    except EvaluationDatasetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EvaluationAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return _to_dataset_response(ds, cases)


@router.post("/datasets", response_model=EvaluationDatasetResponse, status_code=status.HTTP_201_CREATED)
def create_dataset(
    payload: EvaluationDatasetCreateRequest,
    current_user: UserModel = Depends(require_operator),
    dataset_service: EvaluationDatasetService = Depends(get_evaluation_dataset_service),
) -> EvaluationDatasetResponse:
    """Create a new versioned synthetic evaluation dataset."""
    try:
        ds = dataset_service.create_dataset(
            user_id=current_user.id,
            payload=payload,
            is_admin=(current_user.role == "admin"),
        )
    except EvaluationAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except EvaluationValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return _to_dataset_response(ds, ds.cases)


@router.put("/datasets/{dataset_id}", response_model=EvaluationDatasetResponse)
def update_dataset(
    dataset_id: str,
    payload: EvaluationDatasetUpdateRequest,
    current_user: UserModel = Depends(require_operator),
    dataset_service: EvaluationDatasetService = Depends(get_evaluation_dataset_service),
) -> EvaluationDatasetResponse:
    """Update an evaluation dataset and bump its version when cases change."""
    try:
        ds = dataset_service.update_dataset(
            dataset_id=dataset_id,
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


@router.post("/runs", response_model=EvaluationRunResponse, status_code=status.HTTP_201_CREATED)
def start_evaluation_run(
    payload: EvaluationRunStartRequest,
    current_user: UserModel = Depends(require_operator),
    runner: EvaluationRunner = Depends(get_evaluation_runner),
) -> EvaluationRunResponse:
    """Start a bounded, deterministic-first evaluation run."""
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
def list_evaluation_runs(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(require_operator),
    report_service: EvaluationReportService = Depends(get_evaluation_report_service),
) -> List[EvaluationRunResponse]:
    """List evaluation runs owned by the authenticated operator/admin."""
    runs = report_service.list_runs(user_id=current_user.id, limit=limit, offset=offset)
    return [_to_run_response(r) for r in runs]


@router.get("/runs/{run_id}", response_model=EvaluationRunResponse)
def get_evaluation_run(
    run_id: str,
    current_user: UserModel = Depends(require_operator),
    report_service: EvaluationReportService = Depends(get_evaluation_report_service),
) -> EvaluationRunResponse:
    """Retrieve detailed results and failure explanations for an evaluation run."""
    try:
        run, results = report_service.get_run_details(run_id=run_id, user_id=current_user.id)
    except EvaluationRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _to_run_response(run, results)


@router.get("/metrics", response_model=EvaluationMetricsResponse)
def get_evaluation_metrics(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: UserModel = Depends(require_operator),
    report_service: EvaluationReportService = Depends(get_evaluation_report_service),
) -> EvaluationMetricsResponse:
    """Retrieve aggregate evaluation metrics across the user's completed runs."""
    return report_service.get_metrics(user_id=current_user.id, limit=limit)


@router.post("/compare", response_model=RegressionReportResponse)
def compare_evaluation_runs(
    payload: BenchmarkCompareRequest,
    current_user: UserModel = Depends(require_operator),
    regression_service: RegressionService = Depends(get_regression_service),
) -> RegressionReportResponse:
    """Compare two evaluation runs, detect regressions/improvements, and persist a regression report."""
    try:
        return regression_service.compare_runs(
            baseline_run_id=payload.baseline_run_id,
            candidate_run_id=payload.candidate_run_id,
            user_id=current_user.id,
            persist=True,
        )
    except EvaluationRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/regressions", response_model=List[RegressionReportSummary])
def list_regression_reports(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(require_operator),
    regression_service: RegressionService = Depends(get_regression_service),
) -> List[RegressionReportSummary]:
    """List persisted regression reports owned by the authenticated operator/admin."""
    return regression_service.list_reports(user_id=current_user.id, limit=limit, offset=offset)


@router.get("/regressions/{report_id}", response_model=RegressionReportResponse)
def get_regression_report(
    report_id: str,
    current_user: UserModel = Depends(require_operator),
    regression_service: RegressionService = Depends(get_regression_service),
) -> RegressionReportResponse:
    """Retrieve a detailed regression report owned by the authenticated operator/admin."""
    try:
        return regression_service.get_report(report_id=report_id, user_id=current_user.id)
    except RegressionReportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/trends", response_model=EvaluationTrendsResponse)
def get_evaluation_trends(
    dataset_id: Optional[str] = Query(default=None, max_length=36),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: UserModel = Depends(require_operator),
    regression_service: RegressionService = Depends(get_regression_service),
) -> EvaluationTrendsResponse:
    """View bounded historical evaluation score, category, difficulty, regression, and version trends."""
    return regression_service.get_trends(user_id=current_user.id, dataset_id=dataset_id, limit=limit)
