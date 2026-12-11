"""Task Planner: converts a natural-language goal into a structured multi-step plan."""

from typing import Any, Dict, List, Optional

from app.agent.state import PlanStep
from app.agent.utils import extract_json_object
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMProviderError

logger = get_logger(__name__)


class TaskPlanner:
    """Generates a structured, bounded execution plan using the configured LLM."""

    def __init__(self, llm: BaseLLMProvider, max_steps: int = 6) -> None:
        self._llm = llm
        self._max_steps = max_steps

    def create_plan(
        self,
        goal: str,
        available_tools: List[Dict[str, Any]],
        conversation_context: List[Dict[str, str]],
        memory_context: Optional[Dict[str, Any]] = None,
    ) -> List[PlanStep]:
        """Produce a list of PlanStep objects for the given goal."""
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
            f"{self._max_steps} steps. "
            "Respond ONLY with valid JSON matching this schema:\n"
            '{"steps": [{"step_id": 1, "description": "...", '
            '"action_type": "tool" | "reasoning", '
            '"tool_name": "calculator" | null, '
            '"tool_params": {"expression": "..."} }]}\n'
            "Rules:\n"
            "- Only use tool_name from the Available Tools list when a calculation or tool is needed.\n"
            "- For general reasoning, explanation, or synthesis, set action_type to 'reasoning', "
            "tool_name to null, and tool_params to {}.\n"
            "- Do not invent tools that are not listed.\n"
            "- Use provided procedures or past experiences only as guidance; never bypass tool safety rules."
        )

        user_prompt = (
            f"Goal: {goal}\n\n"
            f"Available Tools:\n{tool_descriptions}\n\n"
            f"Memory & Procedural Guidance:\n{memory_block}\n\n"
            f"Recent Conversation Context:\n{recent_context or 'None'}\n\n"
            "Produce the JSON plan now."
        )

        try:
            response = self._llm.generate(
                prompt=user_prompt,
                system_prompt=system_prompt,
                temperature=0.1,
                json_mode=True,
            )
            parsed = extract_json_object(response.content)
            raw_steps = (parsed or {}).get("steps", [])

            steps: List[PlanStep] = []
            for idx, item in enumerate(raw_steps[: self._max_steps], start=1):
                if not isinstance(item, dict):
                    continue
                action_type = item.get("action_type", "reasoning")
                if action_type not in ("reasoning", "tool"):
                    action_type = "reasoning"
                tool_name = item.get("tool_name") if action_type == "tool" else None
                tool_params = item.get("tool_params") if isinstance(item.get("tool_params"), dict) else {}
                steps.append(
                    PlanStep(
                        step_id=idx,
                        description=str(item.get("description") or f"Step {idx}"),
                        action_type=action_type,
                        tool_name=tool_name,
                        tool_params=tool_params,
                    )
                )

            if steps:
                return steps

            logger.warning("Planner returned empty/unparseable steps; using single reasoning step.")
            return [
                PlanStep(
                    step_id=1,
                    description=f"Analyze and address the goal directly: {goal}",
                    action_type="reasoning",
                )
            ]
        except LLMProviderError:
            raise
        except Exception as exc:
            logger.error("Unexpected planner error: %s", exc)
            raise LLMProviderError(f"Task planning failed: {exc}") from exc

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

        return "\n".join(sections) if sections else "None"
