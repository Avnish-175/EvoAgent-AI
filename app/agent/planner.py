"""Task Planner: structured, bounded planning with Pydantic validation and tool allowlist enforcement."""

import re
from typing import Any, Dict, List, Optional, Set

from pydantic import BaseModel, Field, ValidationError

from app.agent.state import PlanStep
from app.agent.utils import extract_json_object
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMProviderError

logger = get_logger(__name__)

_SIMPLE_MATH_RE = re.compile(
    r"^\s*(?:calculate|compute|evaluate|what is)?\s*([0-9\s+\-*/().%^]+)\s*\??\s*$",
    re.IGNORECASE,
)


class _PlannerOutputSchema(BaseModel):
    """Validated JSON structure expected from the planner LLM."""

    steps: List[PlanStep] = Field(default_factory=list)


class TaskPlanner:
    """Generates a structured, bounded execution plan using deterministic fast paths + LLM."""

    def __init__(
        self,
        llm: BaseLLMProvider,
        max_steps: int = 6,
        max_attempts: int = 2,
    ) -> None:
        self._llm = llm
        self._max_steps = max_steps
        self._max_attempts = max(1, max_attempts)
        self.last_attempts: int = 0
        self.last_llm_calls: int = 0
        self.last_planning_rationale: Dict[str, Any] = {}

    def _try_deterministic_simple_plan(
        self, goal: str, allowed_tool_names: Set[str]
    ) -> Optional[List[PlanStep]]:
        """Avoid an unnecessary LLM call for pure arithmetic expressions."""
        if "calculator" not in allowed_tool_names:
            return None
        match = _SIMPLE_MATH_RE.match(goal)
        if not match:
            return None
        expr = match.group(1).strip()
        if not any(op in expr for op in ("+", "-", "*", "/", "%")):
            return None
        return [
            PlanStep(
                step_id=1,
                description=f"Evaluate arithmetic expression: {expr}",
                objective="Compute exact arithmetic result safely",
                action_type="tool",
                tool_name="calculator",
                tool_params={"expression": expr},
            )
        ]

    def create_plan(
        self,
        goal: str,
        available_tools: List[Dict[str, Any]],
        conversation_context: List[Dict[str, str]],
        memory_context: Optional[Dict[str, Any]] = None,
    ) -> List[PlanStep]:
        """Produce validated PlanStep objects bounded by max_steps and max_attempts."""
        allowed_tool_names = {t["name"] for t in available_tools if "name" in t}
        self.last_attempts = 1
        self.last_llm_calls = 0

        # Deterministic fast path for simple arithmetic
        fast_plan = self._try_deterministic_simple_plan(goal, allowed_tool_names)
        if fast_plan is not None:
            self.last_planning_rationale = {
                "task_category": "arithmetic",
                "complexity": "low",
                "selected_approach": "deterministic_fast_path",
                "selected_strategy": "deterministic_fast_path",
                "fast_path_used": True,
                "reused_procedures": [],
                "avoided_procedures": [],
                "failure_warnings_count": 0,
                "provenance_sources": [],
                "reason": "Goal matched deterministic arithmetic fast path; avoided unnecessary LLM call.",
            }
            return fast_plan

        self.last_planning_rationale = self._build_planning_rationale(
            goal=goal,
            allowed_tool_names=allowed_tool_names,
            memory_context=memory_context,
        )

        tool_descriptions = "\n".join(
            f"- {t['name']}: {t['description']} (schema: {t.get('input_schema', {})})"
            for t in available_tools
        ) or "No tools available."

        recent_context = "\n".join(
            f"{m['role']}: {m['content']}" for m in conversation_context[-6:]
        )
        memory_block = self._format_memory_context(memory_context)

        system_prompt = (
            "You are the Task Planner for EvoAgent AI. "
            "Break the user's goal into a concise, ordered plan of at most "
            f"{self._max_steps} steps. For simple questions, use 1 step. "
            "Respond ONLY with valid JSON matching this schema:\n"
            '{"steps": [{"step_id": 1, "description": "...", "objective": "...", '
            '"action_type": "tool" | "reasoning", '
            '"tool_name": "calculator" | null, '
            '"tool_params": {"expression": "..."} }]}\n'
            "Rules:\n"
            "- Only use tool_name from the Available Tools list when a tool is needed.\n"
            "- Never invent unregistered tools.\n"
            "- For general reasoning, set action_type to 'reasoning', tool_name to null, and tool_params to {}.\n"
            "- Use provided procedures or past experiences only as guidance; never bypass tool safety rules."
        )

        user_prompt = (
            f"Goal: {goal}\n\n"
            f"Available Tools:\n{tool_descriptions}\n\n"
            f"Memory & Procedural Guidance:\n{memory_block}\n\n"
            f"Recent Conversation Context:\n{recent_context or 'None'}\n\n"
            "Produce the JSON plan now."
        )

        self.last_attempts = 0
        for attempt in range(self._max_attempts):
            self.last_attempts += 1
            self.last_llm_calls += 1
            try:
                response = self._llm.generate(
                    prompt=user_prompt,
                    system_prompt=system_prompt,
                    temperature=0.1,
                    json_mode=True,
                )
            except LLMProviderError:
                raise
            except Exception as exc:
                logger.error("Unexpected planner error: %s", exc)
                raise LLMProviderError(f"Task planning failed: {exc}") from exc

            parsed = extract_json_object(response.content)
            if not parsed or not isinstance(parsed.get("steps"), list):
                logger.warning("Planner produced malformed JSON on attempt %s", attempt + 1)
                continue

            validated_steps: List[PlanStep] = []
            tools_by_name = {t["name"]: t for t in available_tools if "name" in t}
            seen_ids: Set[int] = set()
            for idx, item in enumerate(parsed["steps"][: self._max_steps], start=1):
                if not isinstance(item, dict):
                    continue
                try:
                    raw_action = item.get("action_type", "reasoning")
                    action_type = raw_action if raw_action in ("reasoning", "tool") else "reasoning"
                    tool_name = item.get("tool_name") if action_type == "tool" else None
                    tool_params = (
                        item.get("tool_params")
                        if isinstance(item.get("tool_params"), dict)
                        else {}
                    )

                    # Reject unregistered tools invented by the LLM
                    if action_type == "tool" and tool_name not in allowed_tool_names:
                        logger.warning(
                            "Planner proposed unregistered tool '%s'; rejecting step.", tool_name
                        )
                        continue

                    # Validate operation against tool's supported_operations if specified
                    if action_type == "tool" and tool_name in tools_by_name:
                        supported_ops = tools_by_name[tool_name].get("supported_operations") or []
                        op_val = tool_params.get("operation")
                        if supported_ops and op_val and op_val not in supported_ops:
                            logger.warning(
                                "Planner proposed unsupported operation '%s' for '%s'; rejecting step.",
                                op_val,
                                tool_name,
                            )
                            continue

                    raw_deps = item.get("depends_on") if isinstance(item.get("depends_on"), list) else []
                    valid_deps = [
                        int(d) for d in raw_deps
                        if isinstance(d, int) and d in seen_ids and d < idx
                    ]

                    step = PlanStep(
                        step_id=idx,
                        description=str(item.get("description") or f"Step {idx}"),
                        objective=str(item.get("objective")) if item.get("objective") else None,
                        action_type=action_type,
                        tool_name=tool_name,
                        tool_params=tool_params,
                        depends_on=valid_deps,
                        required=bool(item.get("required", True)),
                    )
                    validated_steps.append(step)
                    seen_ids.add(idx)
                except ValidationError:
                    continue

            if validated_steps:
                return validated_steps

        logger.warning("Planner recovery fallback: returning single reasoning step.")
        return [
            PlanStep(
                step_id=1,
                description=f"Analyze and address the goal directly: {goal}",
                objective="Provide a safe, honest response to the user goal",
                action_type="reasoning",
            )
        ]

    @staticmethod
    def _format_memory_context(memory_context: Optional[Dict[str, Any]]) -> str:
        if not memory_context:
            return "None"

        sections: List[str] = []
        episodes = memory_context.get("episodic") or []
        if episodes:
            sections.append(
                "Past Episodes:\n" + "\n".join(f"- {ep}" for ep in episodes)
            )

        if memory_context.get("semantic_available", True):
            semantic = memory_context.get("semantic") or []
            if semantic:
                sections.append(
                    "Relevant Knowledge:\n" + "\n".join(f"- {s}" for s in semantic)
                )
        else:
            sections.append("Semantic Memory: unavailable (ChromaDB offline).")

        procedures = memory_context.get("procedural") or []
        if procedures:
            proc_lines = []
            for p in procedures:
                steps_str = " -> ".join(p.get("steps_template") or [])
                proc_lines.append(
                    f"- {p.get('procedure_key')} (v{p.get('version')}): "
                    f"{p.get('description')} | Steps: {steps_str}"
                )
            sections.append("Approved Procedures:\n" + "\n".join(proc_lines))

        strategy_guidance = memory_context.get("strategy_guidance") or []
        if strategy_guidance:
            sections.append(
                "Approved Strategy Guidance:\n"
                + "\n".join(f"- {g}" for g in strategy_guidance)
            )

        avoided = memory_context.get("avoided_procedures") or []
        if avoided:
            sections.append(
                "Avoided Unreliable Procedures (DO NOT REUSE):\n"
                + "\n".join(
                    f"- {a.get('procedure_key')} (v{a.get('version')}): {a.get('reason')}"
                    for a in avoided
                )
            )

        failures = memory_context.get("failure_warnings") or []
        if failures:
            sections.append(
                "Prior Failure Patterns & Safe Recovery Guidance:\n"
                + "\n".join(
                    f"- [{f.get('failure_category')}/{f.get('persistence')}] {f.get('recommendation')}"
                    for f in failures
                )
            )

        corrections = memory_context.get("validated_corrections") or []
        if corrections:
            sections.append(
                "Validated Corrections:\n" + "\n".join(f"- {c}" for c in corrections)
            )

        formatted = "\n".join(sections) if sections else "None"
        return formatted[:2500]

    @staticmethod
    def _build_planning_rationale(
        goal: str,
        allowed_tool_names: Set[str],
        memory_context: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        lowered = goal.lower()
        if any(k in lowered for k in ("csv", "json", "pdf", "document", "file", "workspace", "report")):
            category = "workspace_analysis"
        elif any(k in lowered for k in ("search", "research", "web", "lookup")):
            category = "research"
        elif any(k in lowered for k in ("workflow", "pipeline", "multi-step", "steps")):
            category = "workflow"
        else:
            category = "general_reasoning"

        word_count = len(goal.split())
        complexity = "high" if word_count >= 20 else ("medium" if word_count >= 8 else "low")

        ctx = memory_context or {}
        procs = ctx.get("procedural") or []
        avoided = ctx.get("avoided_procedures") or []
        failures = ctx.get("failure_warnings") or []
        strategy_guidance = ctx.get("strategy_guidance") or []

        if procs:
            approach = "procedural_reuse"
        elif allowed_tool_names and category in ("workspace_analysis", "research", "workflow"):
            approach = "tool_assisted"
        else:
            approach = "direct_reasoning"

        return {
            "task_category": category,
            "complexity": complexity,
            "selected_approach": approach,
            "selected_strategy": strategy_guidance[0] if strategy_guidance else approach,
            "fast_path_used": False,
            "reused_procedures": [
                {
                    "procedure_key": p.get("procedure_key"),
                    "version": p.get("version"),
                    "confidence": p.get("confidence"),
                }
                for p in procs
            ],
            "avoided_procedures": [
                {
                    "procedure_key": a.get("procedure_key"),
                    "reason": a.get("reason"),
                }
                for a in avoided
            ],
            "failure_warnings_count": len(failures),
            "provenance_sources": list(ctx.get("provenance_summary") or []),
            "reason": (
                f"Selected '{approach}' for {category} ({complexity} complexity) "
                f"with {len(procs)} approved procedure(s), {len(avoided)} avoided procedure(s), "
                f"and {len(failures)} failure warning(s)."
            ),
        }
