"""TaskService: manages tasks, session state, memory integration, execution logs, and agent runs."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.agent.evaluator import ResultEvaluator
from app.agent.executor import TaskExecutor
from app.agent.orchestrator import AgentOrchestrator
from app.agent.reflection import ReflectionComponent
from app.agent.state import StepExecutionRecord
from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import (
    ConversationMessageModel,
    ExecutionLogModel,
    FeedbackModel,
    SessionModel,
    TaskModel,
    ToolApprovalModel,
)
from app.learning.failure_learner import FailureLearner
from app.learning.strategy_optimizer import PostgresStrategyOptimizer
from app.llm.factory import get_llm_provider
from app.memory.base import MemoryItem, MemoryQuery
from app.memory.episodic import EpisodeRecord, PostgresEpisodicMemory
from app.memory.procedural import PostgresProceduralMemory
from app.memory.retriever import HybridMemoryRetriever
from app.memory.semantic import SemanticMemoryStore
from app.memory.working import WorkingMemory
from app.schemas.feedback import FeedbackCreateRequest
from app.services.approval_service import ApprovalService
from app.services.learning_service import LearningService
from app.tools.base import ToolResult
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)


class TaskNotFoundError(Exception):
    """Raised when a requested task does not exist."""


class TaskAccessDeniedError(Exception):
    """Raised when a user attempts to access another user's task or session."""


class TaskService:
    """Coordinates persistence, memory retrieval/recording, and agent orchestration."""

    def __init__(
        self,
        db: Session,
        settings: Settings,
        tool_registry: ToolRegistry,
        working_memory: WorkingMemory,
        semantic_memory: SemanticMemoryStore,
        episodic_memory: PostgresEpisodicMemory,
        procedural_memory: PostgresProceduralMemory,
        learning_service: Optional[LearningService] = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._tools = tool_registry
        self._working_memory = working_memory
        self._semantic_memory = semantic_memory
        self._episodic_memory = episodic_memory
        self._procedural_memory = procedural_memory
        self._learning_service = learning_service or LearningService(db=db)

    def get_or_create_session(
        self, session_id: Optional[str] = None, user_id: Optional[str] = None
    ) -> SessionModel:
        if session_id:
            existing = (
                self._db.query(SessionModel)
                .filter(SessionModel.id == session_id)
                .first()
            )
            if existing:
                if user_id is not None and existing.user_id != user_id:
                    raise TaskAccessDeniedError(
                        "Access denied to the requested session."
                    )
                return existing

        new_session = SessionModel(
            id=session_id or str(uuid.uuid4()),
            user_id=user_id,
        )
        self._db.add(new_session)
        self._db.commit()
        self._db.refresh(new_session)
        return new_session

    def create_task(
        self,
        goal: str,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> TaskModel:
        session = self.get_or_create_session(session_id, user_id=user_id)
        task = TaskModel(
            user_id=user_id,
            session_id=session.id,
            goal=goal.strip(),
            status="created",
        )
        self._db.add(task)
        # Flush so task.id is guaranteed to be populated before referencing it
        self._db.flush()
        self._db.add(
            ConversationMessageModel(
                user_id=user_id,
                session_id=session.id,
                role="user",
                content=goal.strip(),
                task_id=task.id,
            )
        )
        self._db.commit()
        self._db.refresh(task)
        return task

    def _retrieve_memory_context(
        self, task: TaskModel
    ) -> Tuple[Dict[str, Any], List[str]]:
        """Retrieve ranked, bounded, user-isolated context via HybridMemoryRetriever."""
        retriever = HybridMemoryRetriever(
            settings=self._settings,
            episodic_memory=self._episodic_memory,
            semantic_memory=self._semantic_memory,
            procedural_memory=self._procedural_memory,
        )
        available_tool_names = {t["name"] for t in self._tools.list_tools() if "name" in t}
        context, reused_keys, _ = retriever.retrieve_context(
            goal=task.goal,
            user_id=task.user_id,
            session_id=task.session_id,
            available_tools=available_tool_names,
        )

        strategy_guidance: List[str] = []
        try:
            strategy_guidance = self._learning_service.get_active_strategy_guidance()
            selected_strat = PostgresStrategyOptimizer(self._db).select_strategy_for_context(
                task_category="general_reasoning",
                user_id=task.user_id,
            )
            if selected_strat.get("guidance") and selected_strat["guidance"] not in strategy_guidance:
                strategy_guidance.insert(0, str(selected_strat["guidance"]))
            context["selected_strategy"] = selected_strat
        except Exception as exc:
            logger.warning("Strategy guidance retrieval failed: %s", exc)

        context["strategy_guidance"] = strategy_guidance
        return context, reused_keys

    def _persist_post_execution_memory(
        self, task: TaskModel, reused_keys: List[str]
    ) -> None:
        """Record episodic outcome, update reused procedure stats, and store semantic insight."""
        plan_steps = task.plan_json or []
        plan_summary = "; ".join(
            str(step.get("description", "")) for step in plan_steps[:6]
        ) or "No plan steps recorded."
        response_summary = (task.final_response or "")[:500] or None

        try:
            self._episodic_memory.record_episode(
                EpisodeRecord(
                    user_id=task.user_id,
                    task_id=task.id,
                    session_id=task.session_id,
                    goal=task.goal,
                    plan_summary=plan_summary[:1000],
                    outcome=task.status,
                    final_response_summary=response_summary,
                    evaluation_json=task.evaluation_json,
                    reflection_json=task.reflection_json,
                )
            )
        except Exception as exc:
            logger.warning("Failed to persist episodic record for task %s: %s", task.id, exc)

        # Update procedure outcome stats only when task reached a terminal outcome
        if task.status in ("completed", "failed") and reused_keys:
            succeeded = task.status == "completed" and bool(
                (task.evaluation_json or {}).get("task_succeeded", True)
            )
            for key in reused_keys:
                self._procedural_memory.record_procedure_outcome(
                    procedure_key=key,
                    succeeded=succeeded,
                    user_id=task.user_id,
                )

        # Record structured failure pattern without treating it as successful learning
        if task.status == "failed" or (
            task.status == "completed" and (task.evaluation_json or {}).get("task_succeeded") is False
        ):
            try:
                FailureLearner(self._db).analyze_and_record_failure(
                    user_id=task.user_id,
                    task_id=task.id,
                    goal=task.goal,
                    error_message=task.error_message,
                    evaluation=task.evaluation_json,
                    reused_procedure_keys=reused_keys,
                )
            except Exception as exc:
                logger.warning("Failure pattern recording skipped (%s)", exc)

        # Store concise semantic insight only for verified completed tasks
        if task.status == "completed" and response_summary:
            try:
                if self._semantic_memory.health_check():
                    insight = f"Goal: {task.goal[:200]} | Outcome: {response_summary[:300]}"
                    self._semantic_memory.store(
                        MemoryItem(
                            memory_type="semantic",
                            content=insight,
                            user_id=task.user_id,
                            session_id=task.session_id,
                            task_id=task.id,
                            metadata={"source": "task_completion"},
                        )
                    )
            except Exception as exc:
                logger.warning("Semantic memory store skipped (%s)", exc)

    def submit_task(
        self,
        task_id: str,
        model_override: Optional[str] = None,
        approved_external_tools: bool = False,
        user_id: Optional[str] = None,
    ) -> TaskModel:
        task = self.get_task(task_id, user_id=user_id)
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
            max_planning_attempts=self._settings.agent_max_planning_attempts,
            max_evaluation_attempts=self._settings.agent_max_evaluation_attempts,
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

        # Store active goal in working memory (user-scoped session key)
        self._working_memory.store(
            MemoryItem(
                memory_type="working",
                content=f"Goal: {task.goal}",
                user_id=task.user_id,
                session_id=f"{task.user_id}:{task.session_id}" if task.user_id else task.session_id,
                task_id=task.id,
            )
        )

        # Retrieve memory context before planning
        memory_context, reused_keys = self._retrieve_memory_context(task)

        try:
            final_state = orchestrator.run(
                task_id=task.id,
                session_id=task.session_id,
                goal=task.goal,
                conversation_context=context,
                approved_external_tools=approved_external_tools,
                memory_context=memory_context,
                reused_procedure_keys=reused_keys,
                user_id=task.user_id,
            )

            eval_dict = dict(final_state.get("evaluation") or {})
            eval_dict["runtime_metrics"] = {
                "llm_calls": final_state.get("llm_calls", 0),
                "planning_attempts": final_state.get("planning_attempts", 0),
                "evaluation_attempts": final_state.get("evaluation_attempts", 0),
                "memory_retrieval_count": final_state.get("memory_retrieval_count", 0),
                "reused_procedures_count": len(reused_keys),
            }
            eval_dict["adaptive_intelligence"] = {
                "planning_rationale": final_state.get("planning_rationale") or {},
                "provenance_summary": memory_context.get("provenance_summary") or [],
                "avoided_procedures": memory_context.get("avoided_procedures") or [],
                "failure_warnings": memory_context.get("failure_warnings") or [],
                "selected_strategy": memory_context.get("selected_strategy") or {},
            }
            task.plan_json = final_state.get("plan")
            task.final_response = final_state.get("final_response")
            task.evaluation_json = eval_dict
            task.reflection_json = final_state.get("reflection")
            task.error_message = final_state.get("error_message")
            task.status = final_state.get("status", "failed")
            task.completed_at = datetime.now(timezone.utc)

            for log_entry in final_state.get("execution_logs", []):
                self._db.add(
                    ExecutionLogModel(
                        user_id=task.user_id,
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
                        user_id=task.user_id,
                        session_id=task.session_id,
                        role="assistant",
                        content=task.final_response,
                        task_id=task.id,
                    )
                )

            self._db.commit()
            self._db.refresh(task)

            # Create durable human-in-the-loop approval request if paused
            pending_step = final_state.get("pending_approval_step")
            if task.status == "awaiting_approval" and pending_step and task.user_id:
                ApprovalService(self._db, self._tools).create_approval_request(
                    user_id=task.user_id,
                    task_id=task.id,
                    session_id=task.session_id,
                    step_id=pending_step.get("step_id"),
                    tool_name=pending_step.get("tool_name") or "",
                    action_description=pending_step.get("description") or task.goal,
                    arguments=pending_step.get("tool_params") or {},
                    expires_minutes=self._settings.approval_expiration_minutes,
                    idempotency_key=f"task:{task.id}:step:{pending_step.get('step_id')}",
                )

            # Persist post-execution episodic, procedural, and semantic updates
            self._persist_post_execution_memory(task, reused_keys)

            # Run optional, idempotent learning cycle (never blocks task execution)
            if task.status in ("completed", "failed"):
                try:
                    self._learning_service.run_learning_cycle(
                        task_id=task.id, user_id=task.user_id
                    )
                except Exception as learn_exc:
                    logger.warning("Post-task learning cycle failed for %s: %s", task.id, learn_exc)

            return task

        except Exception as exc:
            logger.exception("Unhandled error running task %s: %s", task.id, exc)
            self._db.rollback()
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
            self._persist_post_execution_memory(task, reused_keys)
            return task

    def get_task(self, task_id: str, user_id: Optional[str] = None) -> TaskModel:
        task = self._db.query(TaskModel).filter(TaskModel.id == task_id).first()
        if not task:
            raise TaskNotFoundError(f"Task '{task_id}' not found.")
        if user_id is not None and task.user_id != user_id:
            raise TaskAccessDeniedError("Access denied to the requested task.")
        return task

    def list_tasks(
        self,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
        limit: int = 25,
    ) -> List[TaskModel]:
        query = self._db.query(TaskModel)
        if user_id is not None:
            query = query.filter(TaskModel.user_id == user_id)
        if session_id:
            query = query.filter(TaskModel.session_id == session_id)
        return query.order_by(desc(TaskModel.created_at)).limit(limit).all()

    def get_execution_history(
        self, task_id: str, user_id: Optional[str] = None
    ) -> List[ExecutionLogModel]:
        self.get_task(task_id, user_id=user_id)
        return (
            self._db.query(ExecutionLogModel)
            .filter(ExecutionLogModel.task_id == task_id)
            .order_by(ExecutionLogModel.step_index.asc())
            .all()
        )

    def get_session_messages(
        self, session_id: str, user_id: Optional[str] = None
    ) -> List[ConversationMessageModel]:
        if user_id is not None:
            sess = (
                self._db.query(SessionModel)
                .filter(SessionModel.id == session_id)
                .first()
            )
            if sess and sess.user_id != user_id:
                raise TaskAccessDeniedError("Access denied to the requested session.")
        q = self._db.query(ConversationMessageModel).filter(
            ConversationMessageModel.session_id == session_id
        )
        if user_id is not None:
            q = q.filter(ConversationMessageModel.user_id == user_id)
        return q.order_by(ConversationMessageModel.created_at.asc()).all()

    def add_feedback(
        self,
        task_id: str,
        payload: FeedbackCreateRequest,
        user_id: Optional[str] = None,
    ) -> FeedbackModel:
        task = self.get_task(task_id, user_id=user_id)
        feedback = FeedbackModel(
            user_id=user_id if user_id is not None else task.user_id,
            task_id=task_id,
            rating=payload.rating,
            is_helpful=payload.is_helpful,
            comment=payload.comment,
            correction=payload.correction,
        )
        self._db.add(feedback)
        self._db.commit()
        self._db.refresh(feedback)

        summary = f"Rating {payload.rating}/5"
        if payload.comment:
            summary += f": {payload.comment[:200]}"
        self._episodic_memory.update_feedback_summary(task_id=task_id, feedback_summary=summary)

        # Trigger idempotent learning cycle for this feedback event
        try:
            self._learning_service.run_learning_cycle(
                task_id=task_id, feedback_id=feedback.id, user_id=feedback.user_id
            )
        except Exception as learn_exc:
            logger.warning(
                "Post-feedback learning cycle failed for task %s: %s", task_id, learn_exc
            )

        return feedback

    def resume_after_approval(
        self,
        approval: ToolApprovalModel,
        tool_result: ToolResult,
    ) -> Optional[TaskModel]:
        """Resume a paused task after an approved external/high-impact tool executes."""
        if not approval.task_id:
            return None

        task = self.get_task(approval.task_id, user_id=approval.user_id)
        llm = get_llm_provider(settings=self._settings, model_override=task.model_used)
        executor = TaskExecutor(llm=llm, tool_registry=self._tools)
        evaluator = ResultEvaluator(llm=llm)
        reflection_comp = ReflectionComponent(llm=llm)

        record = StepExecutionRecord(
            step_id=approval.step_id or 1,
            description=approval.action_description,
            action_type="tool",
            tool_name=approval.tool_name,
            success=tool_result.success,
            output=tool_result.output,
            error=tool_result.error,
            requires_approval=False,
        )

        existing_logs = self.get_execution_history(task.id, user_id=task.user_id)
        next_idx = (existing_logs[-1].step_index + 1) if existing_logs else 0

        self._db.add(
            ExecutionLogModel(
                user_id=task.user_id,
                task_id=task.id,
                step_index=next_idx,
                phase="tool_call",
                status="success" if tool_result.success else "failed",
                summary=f"Approved step {record.step_id}: {approval.tool_name}",
                details_json=record.model_dump(),
            )
        )

        final_response = executor.synthesize_final_response(task.goal, [record])
        evaluation = evaluator.evaluate(task.goal, [record], final_response)
        reflection = reflection_comp.reflect(task.goal, [record], evaluation)

        task.final_response = final_response
        task.evaluation_json = evaluation.model_dump()
        task.reflection_json = reflection.model_dump()
        task.status = "completed" if evaluation.task_succeeded else "failed"
        task.error_message = "; ".join(evaluation.issues) if not evaluation.task_succeeded else None
        task.completed_at = datetime.now(timezone.utc)

        self._db.add(
            ConversationMessageModel(
                user_id=task.user_id,
                session_id=task.session_id,
                role="assistant",
                content=final_response,
                task_id=task.id,
            )
        )
        self._db.commit()
        self._db.refresh(task)

        self._persist_post_execution_memory(task, [])
        try:
            self._learning_service.run_learning_cycle(
                task_id=task.id, user_id=task.user_id
            )
        except Exception as learn_exc:
            logger.warning("Post-approval learning cycle failed for %s: %s", task.id, learn_exc)

        return task
