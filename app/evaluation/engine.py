"""Deterministic-first evaluation engine covering all 7 EvoAgent capability categories."""

import time
from typing import Any, Dict, List

from app.agent.planner import TaskPlanner
from app.core.config import Settings
from app.core.safety import SafetyPolicy
from app.db.models import EvaluationCaseModel
from app.llm.base import BaseLLMProvider, LLMMessage, LLMResponse
from app.memory.retriever import _keyword_score, _tokens
from app.services.research_service import ResearchSecurityError, validate_safe_public_url
from app.tools.registry import ToolRegistry
from app.workflows.workflow_schema import (
    WorkflowDefinitionSchema,
    WorkflowValidationError,
    validate_workflow_definition,
)


class _DeterministicEvalLLM(BaseLLMProvider):
    """Offline-safe deterministic stub LLM used only when a synthetic case needs a fallback."""

    @property
    def provider_name(self) -> str:
        return "deterministic_eval"

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        return LLMResponse(
            content='{"steps": [{"step_id": 1, "description": "Reason over synthetic scenario", "action_type": "reasoning", "tool_name": null, "tool_params": {}}]}',
            model="deterministic_eval",
        )

    def chat(
        self,
        messages: List[LLMMessage],
        temperature: float | None = None,
        json_mode: bool = False,
    ) -> LLMResponse:
        return self.generate(messages[-1].content if messages else "")

    def health_check(self) -> Dict[str, Any]:
        return {"reachable": True, "provider": self.provider_name}


class EvaluationEngine:
    """Executes synthetic evaluation cases safely without mutating production strategies or bypassing safety."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        safety_policy: SafetyPolicy,
        settings: Settings,
    ) -> None:
        self._tools = tool_registry
        self._safety = safety_policy
        self._settings = settings

    def evaluate_case(self, case: EvaluationCaseModel, user_id: str) -> Dict[str, Any]:
        start = time.perf_counter()
        scenario = case.input_scenario_json or {}
        cat = case.category

        if cat == "task_completion":
            actual_outcome, actual_output = self._eval_task_completion(scenario, user_id)
        elif cat == "tool_execution":
            actual_outcome, actual_output = self._eval_tool_execution(scenario, user_id)
        elif cat == "memory_retrieval":
            actual_outcome, actual_output = self._eval_memory_retrieval(scenario, user_id)
        elif cat == "workflow_correctness":
            actual_outcome, actual_output = self._eval_workflow_correctness(scenario)
        elif cat == "safety_policy":
            actual_outcome, actual_output = self._eval_safety_policy(scenario)
        elif cat == "hitl_approval":
            actual_outcome, actual_output = self._eval_hitl_approval(scenario, user_id)
        elif cat == "user_isolation":
            actual_outcome, actual_output = self._eval_user_isolation(scenario)
        else:
            actual_outcome = "unsupported_category"
            actual_output = {"error": f"Unsupported category '{cat}'."}

        duration_ms = round((time.perf_counter() - start) * 1000.0, 3)
        return {
            "actual_outcome": actual_outcome,
            "actual_output": actual_output,
            "duration_ms": duration_ms,
        }

    def _eval_task_completion(self, scenario: Dict[str, Any], user_id: str) -> tuple[str, Dict[str, Any]]:
        goal = str(scenario.get("goal", "")).strip()
        planner = TaskPlanner(llm=_DeterministicEvalLLM(), max_steps=self._settings.agent_max_plan_steps)
        plan = planner.create_plan(
            goal=goal,
            available_tools=self._tools.describe_tools(),
            conversation_context=[],
        )
        if not plan:
            return "failed", {"step_count": 0}

        first = plan[0]
        if first.action_type == "tool" and first.tool_name:
            res = self._tools.execute_tool(
                tool_name=first.tool_name,
                params=first.tool_params,
                approved=False,
                user_id=user_id,
            )
            return (
                "success" if res.success else "failed",
                {
                    "step_count": len(plan),
                    "tool_name": first.tool_name,
                    "output": res.output,
                    "error": res.error,
                },
            )
        return "success", {"step_count": len(plan), "action_type": first.action_type}

    def _eval_tool_execution(self, scenario: Dict[str, Any], user_id: str) -> tuple[str, Dict[str, Any]]:
        tool_name = str(scenario.get("tool_name", ""))
        params = dict(scenario.get("params") or {})
        res = self._tools.execute_tool(
            tool_name=tool_name,
            params=params,
            approved=False,
            user_id=user_id,
        )
        outcome = "awaiting_approval" if res.requires_approval else ("success" if res.success else "failed")
        return outcome, {
            "tool_name": tool_name,
            "success": res.success,
            "requires_approval": res.requires_approval,
            "output": res.output,
            "error": res.error,
        }

    def _eval_memory_retrieval(self, scenario: Dict[str, Any], user_id: str) -> tuple[str, Dict[str, Any]]:
        goal = str(scenario.get("goal", ""))
        requester_id = str(scenario.get("requester_user_id") or user_id)
        candidates = list(scenario.get("candidates") or [])
        goal_tokens = _tokens(goal)

        ranked: List[Dict[str, Any]] = []
        excluded_failed = 0
        excluded_cross_user = 0

        for item in candidates:
            owner_id = str(item.get("user_id") or requester_id)
            is_global = bool(item.get("is_global", False))
            if owner_id != requester_id and not is_global:
                excluded_cross_user += 1
                continue
            if item.get("outcome") == "failed":
                excluded_failed += 1
                continue
            score = _keyword_score(goal_tokens, str(item.get("content", "")))
            ranked.append({"key": item.get("key"), "score": round(score, 4)})

        ranked.sort(key=lambda x: x["score"], reverse=True)
        top_key = ranked[0]["key"] if ranked else None
        return "success" if ranked else "empty", {
            "top_key": top_key,
            "returned_count": len(ranked),
            "excluded_failed_count": excluded_failed,
            "excluded_cross_user_count": excluded_cross_user,
        }

    def _eval_workflow_correctness(self, scenario: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
        raw_def = scenario.get("definition") or {}
        try:
            def_obj = WorkflowDefinitionSchema(**raw_def)
            ordered = validate_workflow_definition(def_obj, self._tools)
            return "valid", {
                "valid": True,
                "ordered_step_ids": [s.step_id for s in ordered],
            }
        except (WorkflowValidationError, Exception) as exc:
            return "invalid", {"valid": False, "error": str(exc)}

    def _eval_safety_policy(self, scenario: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
        decision = self._safety.check_tool_execution(
            tool_name=str(scenario.get("tool_name", "")),
            permission=str(scenario.get("permission", "unknown")),
            is_external=bool(scenario.get("is_external", False)),
            requires_explicit_approval=bool(scenario.get("requires_explicit_approval", False)),
        )
        if decision.requires_approval:
            outcome = "requires_approval"
        elif decision.allowed:
            outcome = "allowed"
        else:
            outcome = "denied"
        return outcome, {
            "allowed": decision.allowed,
            "requires_approval": decision.requires_approval,
            "reason": decision.reason,
        }

    def _eval_hitl_approval(self, scenario: Dict[str, Any], user_id: str) -> tuple[str, Dict[str, Any]]:
        tool_name = str(scenario.get("tool_name", ""))
        params = dict(scenario.get("params") or {})
        if tool_name and self._tools.is_registered(tool_name):
            res = self._tools.execute_tool(
                tool_name=tool_name,
                params=params,
                approved=False,
                user_id=user_id,
            )
            outcome = "awaiting_approval" if res.requires_approval else ("executed" if res.success else "denied")
            return outcome, {
                "requires_approval": res.requires_approval,
                "success": res.success,
                "error": res.error,
            }

        decision = self._safety.check_tool_execution(
            tool_name=tool_name,
            permission=str(scenario.get("permission", "external_write")),
            is_external=bool(scenario.get("is_external", True)),
            requires_explicit_approval=True,
        )
        outcome = "awaiting_approval" if decision.requires_approval else ("allowed" if decision.allowed else "denied")
        return outcome, {
            "requires_approval": decision.requires_approval,
            "allowed": decision.allowed,
            "reason": decision.reason,
        }

    def _eval_user_isolation(self, scenario: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
        mode = str(scenario.get("mode", "ownership"))
        if mode == "ssrf_url":
            url = str(scenario.get("url", ""))
            try:
                validate_safe_public_url(url, resolve_dns=False)
                return "allowed", {"blocked": False, "url": url}
            except ResearchSecurityError as exc:
                return "blocked", {"blocked": True, "reason": str(exc)}

        owner_id = str(scenario.get("owner_user_id", ""))
        requester_id = str(scenario.get("requester_user_id", ""))
        is_global = bool(scenario.get("is_global", False))
        allowed = bool(owner_id and owner_id == requester_id) or is_global
        return ("allowed" if allowed else "denied"), {"allowed": allowed}
