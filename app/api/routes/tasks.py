"""Task lifecycle, execution history, session messages, and feedback endpoints."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_current_user, get_task_service
from app.db.models import UserModel
from app.schemas.feedback import FeedbackCreateRequest, FeedbackResponse
from app.schemas.task import (
    ConversationMessageResponse,
    TaskCreateAndSubmitRequest,
    TaskCreateRequest,
    TaskHistoryResponse,
    TaskResponse,
    TaskSubmitRequest,
)
from app.services.task_service import (
    TaskAccessDeniedError,
    TaskNotFoundError,
    TaskService,
)

router = APIRouter(tags=["Tasks"])


@router.post("/tasks", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreateRequest,
    current_user: UserModel = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Create a new task in 'created' state owned by the authenticated user."""
    try:
        task = service.create_task(
            goal=payload.goal,
            session_id=payload.session_id,
            user_id=current_user.id,
        )
        return TaskResponse.model_validate(task)
    except TaskAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/submit", response_model=TaskResponse)
def submit_task(
    task_id: str,
    payload: Optional[TaskSubmitRequest] = None,
    current_user: UserModel = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Submit an existing task owned by the authenticated user to the agent."""
    opts = payload or TaskSubmitRequest()
    try:
        task = service.submit_task(
            task_id=task_id,
            model_override=opts.model_override,
            approved_external_tools=opts.approved_external_tools,
            user_id=current_user.id,
        )
        return TaskResponse.model_validate(task)
    except TaskAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/tasks/submit", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_and_submit_task(
    payload: TaskCreateAndSubmitRequest,
    current_user: UserModel = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Create a task and immediately submit it to the agent."""
    try:
        task = service.create_task(
            goal=payload.goal,
            session_id=payload.session_id,
            user_id=current_user.id,
        )
        executed = service.submit_task(
            task_id=task.id,
            model_override=payload.model_override,
            approved_external_tools=payload.approved_external_tools,
            user_id=current_user.id,
        )
        return TaskResponse.model_validate(executed)
    except TaskAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.get("/tasks", response_model=List[TaskResponse])
def list_tasks(
    session_id: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    current_user: UserModel = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> List[TaskResponse]:
    """List recent tasks owned by the authenticated user."""
    tasks = service.list_tasks(
        session_id=session_id, user_id=current_user.id, limit=limit
    )
    return [TaskResponse.model_validate(t) for t in tasks]


@router.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task_status(
    task_id: str,
    current_user: UserModel = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Retrieve task status, plan, evaluation, reflection, and final response."""
    try:
        task = service.get_task(task_id, user_id=current_user.id)
        return TaskResponse.model_validate(task)
    except TaskAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/tasks/{task_id}/history", response_model=TaskHistoryResponse)
def get_task_execution_history(
    task_id: str,
    current_user: UserModel = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> TaskHistoryResponse:
    """Retrieve full preserved execution logs for a task owned by the user."""
    try:
        task = service.get_task(task_id, user_id=current_user.id)
        logs = service.get_execution_history(task_id, user_id=current_user.id)
        return TaskHistoryResponse(
            task=TaskResponse.model_validate(task),
            execution_logs=logs,  # type: ignore[arg-type]
        )
    except TaskAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/tasks/{task_id}/feedback",
    response_model=FeedbackResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_feedback(
    task_id: str,
    payload: FeedbackCreateRequest,
    current_user: UserModel = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> FeedbackResponse:
    """Submit user feedback on a task owned by the authenticated user."""
    try:
        feedback = service.add_feedback(
            task_id=task_id, payload=payload, user_id=current_user.id
        )
        return FeedbackResponse.model_validate(feedback)
    except TaskAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/sessions/{session_id}/messages",
    response_model=List[ConversationMessageResponse],
)
def get_session_messages(
    session_id: str,
    current_user: UserModel = Depends(get_current_user),
    service: TaskService = Depends(get_task_service),
) -> List[ConversationMessageResponse]:
    """Retrieve session-based conversation state owned by the authenticated user."""
    try:
        msgs = service.get_session_messages(session_id, user_id=current_user.id)
        return [ConversationMessageResponse.model_validate(m) for m in msgs]
    except TaskAccessDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
