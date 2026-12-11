"""LangGraph Agent Orchestrator wiring Planner -> Executor -> Evaluator -> Reflection."""

from typing import Any, Dict, List, Optional

from langgraph.graph import END, StateGraph

from app.agent.evaluator import ResultEvaluator
from app.agent.executor import TaskExecutor
from app.agent.planner import TaskPlanner
from app.agent.reflection import ReflectionComponent
from app.agent.state import (
    AgentGraphState,
    EvaluationResult,
    PlanStep,
    StepExecutionRecord,
)
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMProviderError
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)


class AgentOrchestrator:
    """Orchestrates task execution via a LangGraph StateGraph."""

    def __init__(
        self,
        llm: BaseLLMProvider,
        tool_registry: ToolRegistry,
        max_plan_steps: int = 6,
        max_planning_attempts: int = 2,
        max_evaluation_attempts: int = 1,
    ) -> None:
        self._llm = llm
        self._tools = tool_registry
        self._planner = TaskPlanner(
            llm=llm,
            max_steps=max_plan_steps,
            max_attempts=max_planning_attempts,
        )
        self._executor = TaskExecutor(llm=llm, tool_registry=tool_registry)
        self._evaluator = ResultEvaluator(llm=llm, max_attempts=max_evaluation_attempts)
        self._reflection = ReflectionComponent(llm=llm)
        self._graph = self._build_graph()

    def _build_graph(self) -> Any:
        workflow = StateGraph(AgentGraphState)

        workflow.add_node("plan", self._plan_node)
        workflow.add_node("execute", self._execute_node)
        workflow.add_node("evaluate", self._evaluate_node)
        workflow.add_node("reflect", self._reflect_node)

        workflow.set_entry_point("plan")
        workflow.add_conditional_edges(
            "plan",
            self._route_after_plan,
            {
                "execute": "execute",
                "end": END,
            },
        )
        workflow.add_conditional_edges(
            "execute",
            self._route_after_execute,
            {
                "evaluate": "evaluate",
                "pause": END,
            },
        )
        workflow.add_edge("evaluate", "reflect")
        workflow.add_edge("reflect", END)

        return workflow.compile()

    def _route_after_plan(self, state: AgentGraphState) -> str:
        if state.get("status") == "failed":
            return "end"
        return "execute"

    def _route_after_execute(self, state: AgentGraphState) -> str:
        if state.get("status") == "awaiting_approval":
            return "pause"
        return "evaluate"

    def _plan_node(self, state: AgentGraphState) -> Dict[str, Any]:
        logs = list(state.get("execution_logs", []))
        try:
            plan_steps = self._planner.create_plan(
                goal=state["goal"],
                available_tools=state.get("available_tools", []),
                conversation_context=state.get("conversation_context", []),
                memory_context=state.get("memory_context"),
            )
            plan_dicts = [step.model_dump() for step in plan_steps]
            rationale = dict(self._planner.last_planning_rationale or {})
            logs.append(
                {
                    "step_index": len(logs),
                    "phase": "planner",
                    "status": "success",
                    "summary": f"Created {len(plan_steps)}-step execution plan ({rationale.get('selected_approach', 'standard')}).",
                    "details_json": {"plan": plan_dicts, "planning_rationale": rationale},
                }
            )
            return {
                "plan": plan_dicts,
                "planning_rationale": rationale,
                "status": "running",
                "planning_attempts": self._planner.last_attempts,
                "llm_calls": state.get("llm_calls", 0) + self._planner.last_llm_calls,
                "execution_logs": logs,
            }
        except LLMProviderError as exc:
            logger.error("Planning failed for task %s: %s", state.get("task_id"), exc)
            logs.append(
                {
                    "step_index": len(logs),
                    "phase": "planner",
                    "status": "failed",
                    "summary": f"Planning failed: {exc}",
                    "details_json": {"error": str(exc)},
                }
            )
            return {
                "plan": [],
                "status": "failed",
                "error_message": str(exc),
                "final_response": f"Task planning failed: {exc}",
                "execution_logs": logs,
            }

    def _execute_node(self, state: AgentGraphState) -> Dict[str, Any]:
        logs = list(state.get("execution_logs", []))
        plan_steps = [PlanStep(**item) for item in state.get("plan", [])]
        records = self._executor.execute_plan(
            goal=state["goal"],
            plan=plan_steps,
            approved_external_tools=state.get("approved_external_tools", False),
            user_id=state.get("user_id"),
        )

        for r in records:
            logs.append(
                {
                    "step_index": len(logs),
                    "phase": "tool_call" if r.action_type == "tool" else "executor",
                    "status": "success" if r.success else ("blocked" if r.requires_approval else "failed"),
                    "summary": f"Step {r.step_id}: {r.description}",
                    "details_json": r.model_dump(),
                }
            )

        awaiting_step = next((r for r in records if r.requires_approval), None)
        if awaiting_step is not None:
            plan_step = next(
                (p for p in plan_steps if p.step_id == awaiting_step.step_id), None
            )
            pending_payload = {
                "step_id": awaiting_step.step_id,
                "tool_name": awaiting_step.tool_name,
                "tool_params": plan_step.tool_params if plan_step else {},
                "description": awaiting_step.description,
            }
            return {
                "step_results": [r.model_dump() for r in records],
                "final_response": (
                    f"Paused: action '{awaiting_step.tool_name}' requires human approval "
                    "before execution."
                ),
                "status": "awaiting_approval",
                "pending_approval_step": pending_payload,
                "execution_logs": logs,
            }

        final_response = self._executor.synthesize_final_response(
            goal=state["goal"],
            records=records,
        )

        return {
            "step_results": [r.model_dump() for r in records],
            "final_response": final_response,
            "status": state.get("status", "running"),
            "pending_approval_step": None,
            "execution_logs": logs,
        }

    def _evaluate_node(self, state: AgentGraphState) -> Dict[str, Any]:
        logs = list(state.get("execution_logs", []))
        records = [StepExecutionRecord(**item) for item in state.get("step_results", [])]
        evaluation = self._evaluator.evaluate(
            goal=state["goal"],
            step_results=records,
            final_response=state.get("final_response", ""),
        )

        if state.get("status") == "awaiting_approval":
            final_status = "awaiting_approval"
        else:
            final_status = "completed" if evaluation.task_succeeded else "failed"

        error_message = None
        if final_status == "failed" and evaluation.issues:
            error_message = "; ".join(evaluation.issues)

        logs.append(
            {
                "step_index": len(logs),
                "phase": "evaluator",
                "status": "success" if evaluation.task_succeeded else "failed",
                "summary": evaluation.summary,
                "details_json": evaluation.model_dump(),
            }
        )
        return {
            "evaluation": evaluation.model_dump(),
            "status": final_status,
            "error_message": error_message,
            "evaluation_attempts": self._evaluator.last_attempts,
            "llm_calls": state.get("llm_calls", 0) + self._evaluator.last_llm_calls,
            "execution_logs": logs,
        }

    def _reflect_node(self, state: AgentGraphState) -> Dict[str, Any]:
        logs = list(state.get("execution_logs", []))
        records = [StepExecutionRecord(**item) for item in state.get("step_results", [])]
        eval_dict = state.get("evaluation") or {
            "task_succeeded": False,
            "confidence": 0.0,
            "summary": "Missing evaluation.",
            "issues": [],
        }
        evaluation = EvaluationResult(**eval_dict)
        reflection = self._reflection.reflect(
            goal=state["goal"],
            step_results=records,
            evaluation=evaluation,
        )
        logs.append(
            {
                "step_index": len(logs),
                "phase": "reflection",
                "status": "success",
                "summary": "Recorded post-task reflection.",
                "details_json": reflection.model_dump(),
            }
        )
        return {
            "reflection": reflection.model_dump(),
            "llm_calls": state.get("llm_calls", 0) + self._reflection.last_llm_calls,
            "execution_logs": logs,
        }

    def run(
        self,
        task_id: str,
        session_id: str,
        goal: str,
        conversation_context: List[Dict[str, str]],
        approved_external_tools: bool = False,
        memory_context: Optional[Dict[str, Any]] = None,
        reused_procedure_keys: Optional[List[str]] = None,
        user_id: Optional[str] = None,
    ) -> AgentGraphState:
        """Execute the full LangGraph agent pipeline for a task."""
        initial_state: AgentGraphState = {
            "task_id": task_id,
            "user_id": user_id,
            "session_id": session_id,
            "goal": goal,
            "conversation_context": conversation_context,
            "available_tools": self._tools.list_tools(),
            "approved_external_tools": approved_external_tools,
            "memory_context": memory_context or {},
            "reused_procedure_keys": reused_procedure_keys or [],
            "llm_calls": 0,
            "planning_attempts": 0,
            "evaluation_attempts": 0,
            "memory_retrieval_count": int((memory_context or {}).get("retrieval_count", 0)),
            "execution_logs": [],
            "status": "running",
        }
        result: AgentGraphState = self._graph.invoke(initial_state)
        return result
