"""Human-in-the-loop Approval and read-only Audit Log API endpoints."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import (
    get_approval_service,
    get_audit_service,
    get_current_user,
    get_task_service,
)
from app.db.models import UserModel
from app.schemas.approval import (
    ApprovalListResponse,
    ApprovalResponse,
    ApprovalReviewRequest,
    ApprovalStatusResponse,
    AuditLogListResponse,
    AuditLogResponse,
)
from app.services.approval_service import (
    ApprovalAccessDeniedError,
    ApprovalNotFoundError,
    ApprovalService,
    ApprovalStateError,
)
from app.services.audit_service import AuditService
from app.services.task_service import TaskService

router = APIRouter(prefix="/approvals", tags=["Approvals"])


@router.get("/pending", response_model=ApprovalListResponse)
def list_pending_approvals(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
) -> ApprovalListResponse:
    """List pending approval requests owned by the authenticated user."""
    items, total = service.list_pending(
        user_id=current_user.id, limit=limit, offset=offset
    )
    return ApprovalListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[ApprovalResponse.model_validate(a) for a in items],
    )


@router.get("/history", response_model=ApprovalListResponse)
def list_approval_history(
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
) -> ApprovalListResponse:
    """List all approval requests (pending and historical) owned by the user."""
    items, total = service.list_history(
        user_id=current_user.id, limit=limit, offset=offset
    )
    return ApprovalListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[ApprovalResponse.model_validate(a) for a in items],
    )


@router.get("/audit", response_model=AuditLogListResponse)
def list_audit_logs(
    event_type: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_user),
    audit_service: AuditService = Depends(get_audit_service),
) -> AuditLogListResponse:
    """List immutable audit events (scoped to actor_user_id for standard users)."""
    actor_scope = None if current_user.role in ("operator", "admin") else current_user.id
    items, total = audit_service.list_events(
        actor_user_id=actor_scope,
        event_type=event_type,
        limit=limit,
        offset=offset,
    )
    return AuditLogListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[AuditLogResponse.model_validate(e) for e in items],
    )


@router.get("/{approval_id}", response_model=ApprovalResponse)
def get_approval_details(
    approval_id: str,
    current_user: UserModel = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
) -> ApprovalResponse:
    """Retrieve approval details (owner-only)."""
    try:
        row = service.get_approval(approval_id, user_id=current_user.id)
        return ApprovalResponse.model_validate(row)
    except ApprovalAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/{approval_id}/status", response_model=ApprovalStatusResponse)
def get_approval_status(
    approval_id: str,
    current_user: UserModel = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
) -> ApprovalStatusResponse:
    """Retrieve approval status (owner-only)."""
    try:
        row = service.get_approval(approval_id, user_id=current_user.id)
        return ApprovalStatusResponse.model_validate(row)
    except ApprovalAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{approval_id}/approve", response_model=ApprovalResponse)
def approve_and_execute_action(
    approval_id: str,
    payload: Optional[ApprovalReviewRequest] = None,
    current_user: UserModel = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
    task_service: TaskService = Depends(get_task_service),
) -> ApprovalResponse:
    """Approve a pending request, execute the exact validated action, and resume the task."""
    req = payload or ApprovalReviewRequest()
    try:
        updated = service.approve_and_execute(
            approval_id=approval_id,
            reviewer=current_user,
            notes=req.notes,
            on_executed=task_service.resume_after_approval,
        )
        return ApprovalResponse.model_validate(updated)
    except ApprovalAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ApprovalStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{approval_id}/reject", response_model=ApprovalResponse)
def reject_approval_request(
    approval_id: str,
    payload: Optional[ApprovalReviewRequest] = None,
    current_user: UserModel = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
) -> ApprovalResponse:
    """Reject a pending approval request (prevents execution)."""
    req = payload or ApprovalReviewRequest()
    try:
        updated = service.reject_approval(
            approval_id=approval_id,
            reviewer=current_user,
            notes=req.notes,
        )
        return ApprovalResponse.model_validate(updated)
    except ApprovalAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ApprovalStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{approval_id}/cancel", response_model=ApprovalResponse)
def cancel_approval_request(
    approval_id: str,
    current_user: UserModel = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
) -> ApprovalResponse:
    """Cancel an eligible pending approval request."""
    try:
        updated = service.cancel_approval(approval_id=approval_id, user=current_user)
        return ApprovalResponse.model_validate(updated)
    except ApprovalAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ApprovalStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{approval_id}/retry", response_model=ApprovalResponse)
def retry_failed_approval(
    approval_id: str,
    current_user: UserModel = Depends(get_current_user),
    service: ApprovalService = Depends(get_approval_service),
    task_service: TaskService = Depends(get_task_service),
) -> ApprovalResponse:
    """Retry a failed approval only if the underlying tool is idempotent."""
    try:
        updated = service.retry_failed_approval(
            approval_id=approval_id,
            reviewer=current_user,
            on_executed=task_service.resume_after_approval,
        )
        return ApprovalResponse.model_validate(updated)
    except ApprovalAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ApprovalNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ApprovalStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
