"""Authenticated, RBAC-protected Evaluation Framework endpoints."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import (
    get_evaluation_dataset_service,
    get_evaluation_report_service,
    get_evaluation_runner,
    require_operator,
)
from app.db.models import EvaluationDatasetModel, EvaluationRunModel, UserModel
from app.evaluation import (
    EvaluationAccessDeniedError,
    EvaluationConflictError,
    EvaluationDatasetNotFoundError,
    EvaluationDatasetService,
    EvaluationReportService,
    EvaluationRunNotFoundError,
    EvaluationRunner,
    EvaluationValidationError,
)
from app.schemas.evaluation import (
    EvaluationCaseResponse,
    EvaluationDatasetCreateRequest,
    EvaluationDatasetResponse,
    EvaluationDatasetUpdateRequest,
    EvaluationMetricsResponse,
    EvaluationResultResponse,
    EvaluationRunResponse,
    EvaluationRunStartRequest,
)

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


def _to_dataset_response(ds: EvaluationDatasetModel, cases=None) -> EvaluationDatasetResponse:
    return EvaluationDatasetResponse(
        id=ds.id,
        user_id=ds.user_id,
        name=ds.name,
        description=ds.description,
        version=ds.version,
        is_active=ds.is_active,
        is_global=ds.is_global,
        case_count=len(cases) if cases is not None else len(ds.cases or []),
        created_at=ds.created_at,
        updated_at=ds.updated_at,
        cases=[EvaluationCaseResponse.model_validate(c) for c in cases] if cases is not None else None,
    )


def _to_run_response(run: EvaluationRunModel, results=None) -> EvaluationRunResponse:
    return EvaluationRunResponse(
        id=run.id,
        dataset_id=run.dataset_id,
        dataset_version=run.dataset_version,
        user_id=run.user_id,
        status=run.status,
        overall_score=run.overall_score,
        category_scores_json=run.category_scores_json or {},
        total_cases=run.total_cases,
        passed_cases=run.passed_cases,
        failed_cases=run.failed_cases,
        skipped_cases=run.skipped_cases,
        error_message=run.error_message,
        started_at=run.started_at,
        completed_at=run.completed_at,
        results=[EvaluationResultResponse.model_validate(r) for r in results] if results is not None else None,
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
            max_cases=payload.max_cases,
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
