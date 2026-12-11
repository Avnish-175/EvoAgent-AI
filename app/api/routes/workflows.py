"""Authenticated, user-scoped endpoints for declarative reusable workflows."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_current_user, get_workflow_service
from app.db.models import UserModel, WorkflowModel, WorkflowVersionModel
from app.services.workflow_service import (
    WorkflowAccessDeniedError,
    WorkflowNotFoundError,
    WorkflowService,
    WorkflowStateError,
)
from app.workflows.workflow_schema import (
    WorkflowCreateRequest,
    WorkflowExecuteRequest,
    WorkflowExecutionResponse,
    WorkflowResponse,
    WorkflowRollbackRequest,
    WorkflowUpdateRequest,
    WorkflowValidationError,
)

router = APIRouter(prefix="/workflows", tags=["workflows"])


def _to_workflow_response(
    wf: WorkflowModel,
    active_ver: WorkflowVersionModel | None,
) -> WorkflowResponse:
    return WorkflowResponse(
        id=wf.id,
        user_id=wf.user_id,
        name=wf.name,
        description=wf.description,
        current_version=wf.current_version,
        is_active=wf.is_active,
        is_learned=wf.is_learned,
        is_approved=wf.is_approved,
        created_at=wf.created_at,
        updated_at=wf.updated_at,
        active_definition=active_ver.definition_json if active_ver else None,
    )


@router.get("", response_model=List[WorkflowResponse])
def list_workflows(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_user),
    workflow_service: WorkflowService = Depends(get_workflow_service),
) -> List[WorkflowResponse]:
    """List workflows owned by the authenticated user."""
    workflows = workflow_service.list_workflows(
        user_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    results: List[WorkflowResponse] = []
    for wf in workflows:
        _, active_ver = workflow_service.get_workflow(wf.id, current_user.id)
        results.append(_to_workflow_response(wf, active_ver))
    return results


@router.post("", response_model=WorkflowResponse, status_code=status.HTTP_201_CREATED)
def create_workflow(
    payload: WorkflowCreateRequest,
    current_user: UserModel = Depends(get_current_user),
    workflow_service: WorkflowService = Depends(get_workflow_service),
) -> WorkflowResponse:
    """Create a new declarative, versioned workflow."""
    try:
        wf, active_ver = workflow_service.create_workflow(
            user_id=current_user.id,
            payload=payload,
        )
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return _to_workflow_response(wf, active_ver)


@router.get("/{workflow_id}", response_model=WorkflowResponse)
def get_workflow(
    workflow_id: str,
    current_user: UserModel = Depends(get_current_user),
    workflow_service: WorkflowService = Depends(get_workflow_service),
) -> WorkflowResponse:
    """Retrieve a workflow owned by the authenticated user."""
    try:
        wf, active_ver = workflow_service.get_workflow(workflow_id, current_user.id)
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkflowAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return _to_workflow_response(wf, active_ver)


@router.put("/{workflow_id}", response_model=WorkflowResponse)
def update_workflow(
    workflow_id: str,
    payload: WorkflowUpdateRequest,
    current_user: UserModel = Depends(get_current_user),
    workflow_service: WorkflowService = Depends(get_workflow_service),
) -> WorkflowResponse:
    """Create a new version of an existing workflow."""
    try:
        wf, active_ver = workflow_service.update_workflow(
            workflow_id=workflow_id,
            user_id=current_user.id,
            payload=payload,
        )
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkflowAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except WorkflowValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return _to_workflow_response(wf, active_ver)


@router.post("/{workflow_id}/execute", response_model=WorkflowExecutionResponse)
def execute_workflow(
    workflow_id: str,
    payload: WorkflowExecuteRequest,
    current_user: UserModel = Depends(get_current_user),
    workflow_service: WorkflowService = Depends(get_workflow_service),
) -> WorkflowExecutionResponse:
    """Execute the active version of a user-owned workflow."""
    try:
        execution = workflow_service.execute_workflow(
            workflow_id=workflow_id,
            user_id=current_user.id,
            inputs=payload.inputs,
        )
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkflowAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (WorkflowStateError, WorkflowValidationError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return WorkflowExecutionResponse.model_validate(execution)


@router.get("/{workflow_id}/history", response_model=List[WorkflowExecutionResponse])
def list_workflow_history(
    workflow_id: str,
    limit: int = Query(default=25, ge=1, le=100),
    current_user: UserModel = Depends(get_current_user),
    workflow_service: WorkflowService = Depends(get_workflow_service),
) -> List[WorkflowExecutionResponse]:
    """List execution history for a user-owned workflow."""
    try:
        executions = workflow_service.list_executions(
            workflow_id=workflow_id,
            user_id=current_user.id,
            limit=limit,
        )
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkflowAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return [WorkflowExecutionResponse.model_validate(item) for item in executions]


@router.post("/{workflow_id}/rollback", response_model=WorkflowResponse)
def rollback_workflow(
    workflow_id: str,
    payload: WorkflowRollbackRequest,
    current_user: UserModel = Depends(get_current_user),
    workflow_service: WorkflowService = Depends(get_workflow_service),
) -> WorkflowResponse:
    """Roll back a workflow to a previous version."""
    try:
        wf, active_ver = workflow_service.rollback_workflow(
            workflow_id=workflow_id,
            user_id=current_user.id,
            target_version=payload.target_version,
            reason=payload.reason,
        )
    except WorkflowNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkflowAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except WorkflowStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _to_workflow_response(wf, active_ver)
