"""Task lifecycle, execution history, session messages, and feedback endpoints."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_task_service
from app.schemas.feedback import FeedbackCreateRequest, FeedbackResponse
from app.schemas.task import (
    ConversationMessageResponse,
    TaskCreateAndSubmitRequest,
    TaskCreateRequest,
    TaskHistoryResponse,
    TaskResponse,
    TaskSubmitRequest,
)
from app.services.task_service import TaskNotFoundError, TaskService

router = APIRouter(tags=["Tasks"])


@router.post("/tasks", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreateRequest,
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Create a new task in 'created' state."""
    task = service.create_task(goal=payload.goal, session_id=payload.session_id)
    return TaskResponse.model_validate(task)


@router.post("/tasks/{task_id}/submit", response_model=TaskResponse)
def submit_task(
    task_id: str,
    payload: Optional[TaskSubmitRequest] = None,
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Submit an existing task to the EvoAgent AI orchestrator."""
    opts = payload or TaskSubmitRequest()
    try:
        task = service.submit_task(
            task_id=task_id,
            model_override=opts.model_override,
            approved_external_tools=opts.approved_external_tools,
        )
        return TaskResponse.model_validate(task)
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/tasks/submit", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_and_submit_task(
    payload: TaskCreateAndSubmitRequest,
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Create a task and immediately submit it to the agent."""
    task = service.create_task(goal=payload.goal, session_id=payload.session_id)
    executed = service.submit_task(
        task_id=task.id,
        model_override=payload.model_override,
        approved_external_tools=payload.approved_external_tools,
    )
    return TaskResponse.model_validate(executed)


@router.get("/tasks", response_model=List[TaskResponse])
def list_tasks(
    session_id: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    service: TaskService = Depends(get_task_service),
) -> List[TaskResponse]:
    """List recent tasks, optionally filtered by session_id."""
    tasks = service.list_tasks(session_id=session_id, limit=limit)
    return [TaskResponse.model_validate(t) for t in tasks]


@router.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task_status(
    task_id: str,
    service: TaskService = Depends(get_task_service),
) -> TaskResponse:
    """Retrieve task status, plan, evaluation, reflection, and final response."""
    try:
        task = service.get_task(task_id)
        return TaskResponse.model_validate(task)
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/tasks/{task_id}/history", response_model=TaskHistoryResponse)
def get_task_execution_history(
    task_id: str,
    service: TaskService = Depends(get_task_service),
) -> TaskHistoryResponse:
    """Retrieve full preserved execution logs for a task."""
    try:
        task = service.get_task(task_id)
        logs = service.get_execution_history(task_id)
        return TaskHistoryResponse(
            task=TaskResponse.model_validate(task),
            execution_logs=logs,  # type: ignore[arg-type]
        )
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
    service: TaskService = Depends(get_task_service),
) -> FeedbackResponse:
    """Submit user feedback on a task execution."""
    try:
        feedback = service.add_feedback(task_id=task_id, payload=payload)
        return FeedbackResponse.model_validate(feedback)
    except TaskNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get(
    "/sessions/{session_id}/messages",
    response_model=List[ConversationMessageResponse],
)
def get_session_messages(
    session_id: str,
    service: TaskService = Depends(get_task_service),
) -> List[ConversationMessageResponse]:
    """Retrieve session-based conversation state."""
    msgs = service.get_session_messages(session_id)
    return [ConversationMessageResponse.model_validate(m) for m in msgs]
