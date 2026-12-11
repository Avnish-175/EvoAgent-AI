"""TaskService: manages tasks, session state, execution logs, and agent runs."""

from datetime import datetime, timezone
from typing import Dict, List, Optional
import uuid

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.agent.orchestrator import AgentOrchestrator
from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import (
    ConversationMessageModel,
    ExecutionLogModel,
    FeedbackModel,
    SessionModel,
    TaskModel,
)
from app.llm.factory import get_llm_provider
from app.memory.base import MemoryItem
from app.memory.working import WorkingMemory
from app.schemas.feedback import FeedbackCreateRequest
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)


class TaskNotFoundError(Exception):
    """Raised when a requested task does not exist."""


class TaskService:
    """Coordinates persistence and agent orchestration for tasks."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        tool_registry: ToolRegistry,
        working_memory: WorkingMemory,
    ) -> None:
        self._db = db
        self._settings = settings
        self._tools = tool_registry
        self._working_memory = working_memory

    def get_or_create_session(self, session_id: Optional[str] = None) -> SessionModel:
        if session_id:
            existing = (
                self._db.query(SessionModel)
                .filter(SessionModel.id == session_id)
                .first()
            )
            if existing:
                return existing

        new_session = SessionModel(id=session_id or str(uuid.uuid4()))
        self._db.add(new_session)
        self._db.commit()
        self._db.refresh(new_session)
        return new_session

    def create_task(self, goal: str, session_id: Optional[str] = None) -> TaskModel:
        session = self.get_or_create_session(session_id)
        task = TaskModel(
            session_id=session.id,
            goal=goal.strip(),
            status="created",
        )
        self._db.add(task)
        self._db.add(
            ConversationMessageModel(
                session_id=session.id,
                role="user",
                content=goal.strip(),
                task_id=task.id,
            )
        )
        self._db.commit()
        self._db.refresh(task)
        return task

    def submit_task(
        self,
        task_id: str,
        model_override: Optional[str] = None,
        approved_external_tools: bool = False,
    ) -> TaskModel:
        task = self.get_task(task_id)
        if task.status == "running":
            return task

        llm = get_llm_provider(
            settings=self._settings,
            model_override=model_override,
        )
        orchestrator = AgentOrchestrator(
            llm=llm,
            tool_registry=self._tools,
            max_plan_steps=self._settings.agent_max_plan_steps,
        )

        # Load recent conversation context for this session
        messages = (
            self._db.query(ConversationMessageModel)
            .filter(ConversationMessageModel.session_id == task.session_id)
            .order_by(ConversationMessageModel.created_at.asc())
            .limit(20)
            .all()
        )
        context: List[Dict[str, str]] = [
            {"role": m.role, "content": m.content} for m in messages
        ]

        task.status = "running"
        task.model_used = llm.model_name
        self._db.commit()

        # Store active goal in working memory
        self._working_memory.store(
            MemoryItem(
                memory_type="working",
                content=f"Goal: {task.goal}",
                session_id=task.session_id,
                task_id=task.id,
            )
        )

        try:
            final_state = orchestrator.run(
                task_id=task.id,
                session_id=task.session_id,
                goal=task.goal,
                conversation_context=context,
                approved_external_tools=approved_external_tools,
            )

            task.plan_json = final_state.get("plan")
            task.final_response = final_state.get("final_response")
            task.evaluation_json = final_state.get("evaluation")
            task.reflection_json = final_state.get("reflection")
            task.error_message = final_state.get("error_message")
            task.status = final_state.get("status", "failed")
            task.completed_at = datetime.now(timezone.utc)

            for log_entry in final_state.get("execution_logs", []):
                self._db.add(
                    ExecutionLogModel(
                        task_id=task.id,
                        step_index=log_entry.get("step_index", 0),
                        phase=log_entry.get("phase", "unknown"),
                        status=log_entry.get("status", "failed"),
                        summary=log_entry.get("summary", ""),
                        details_json=log_entry.get("details_json"),
                    )
                )

            if task.final_response:
                self._db.add(
                    ConversationMessageModel(
                        session_id=task.session_id,
                        role="assistant",
                        content=task.final_response,
                        task_id=task.id,
                    )
                )

            self._db.commit()
            self._db.refresh(task)
            return task

        except Exception as exc:
            logger.exception("Unhandled error running task %s: %s", task.id, exc)
            task.status = "failed"
            task.error_message = str(exc)
            task.final_response = f"Execution failed: {exc}"
            task.completed_at = datetime.now(timezone.utc)
            self._db.add(
                ExecutionLogModel(
                    task_id=task.id,
                    step_index=999,
                    phase="orchestrator",
                    status="failed",
                    summary=f"Unhandled exception: {exc}",
                    details_json={"error": str(exc)},
                )
            )
            self._db.commit()
            self._db.refresh(task)
            return task

    def get_task(self, task_id: str) -> TaskModel:
        task = self._db.query(TaskModel).filter(TaskModel.id == task_id).first()
        if not task:
            raise TaskNotFoundError(f"Task '{task_id}' not found.")
        return task

    def list_tasks(
        self, session_id: Optional[str] = None, limit: int = 25
    ) -> List[TaskModel]:
        query = self._db.query(TaskModel)
        if session_id:
            query = query.filter(TaskModel.session_id == session_id)
        return query.order_by(desc(TaskModel.created_at)).limit(limit).all()

    def get_execution_history(self, task_id: str) -> List[ExecutionLogModel]:
        self.get_task(task_id)
        return (
            self._db.query(ExecutionLogModel)
            .filter(ExecutionLogModel.task_id == task_id)
            .order_by(ExecutionLogModel.step_index.asc())
            .all()
        )

    def get_session_messages(self, session_id: str) -> List[ConversationMessageModel]:
        return (
            self._db.query(ConversationMessageModel)
            .filter(ConversationMessageModel.session_id == session_id)
            .order_by(ConversationMessageModel.created_at.asc())
            .all()
        )

    def add_feedback(
        self, task_id: str, payload: FeedbackCreateRequest
    ) -> FeedbackModel:
        self.get_task(task_id)
        feedback = FeedbackModel(
            task_id=task_id,
            rating=payload.rating,
            is_helpful=payload.is_helpful,
            comment=payload.comment,
            correction=payload.correction,
        )
        self._db.add(feedback)
        self._db.commit()
        self._db.refresh(feedback)
        return feedback
