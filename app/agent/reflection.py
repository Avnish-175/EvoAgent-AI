"""Reflection Component: structured post-task reflection with deterministic fast path."""

from typing import List

from app.agent.state import EvaluationResult, ReflectionResult, StepExecutionRecord
from app.agent.utils import extract_json_object
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMProviderError

logger = get_logger(__name__)


class ReflectionComponent:
    """Produces structured post-task reflections without unnecessary LLM overhead."""

    def __init__(self, llm: BaseLLMProvider) -> None:
        self._llm = llm
        self.last_llm_calls: int = 0

    def reflect(
        self,
        goal: str,
        step_results: List[StepExecutionRecord],
        evaluation: EvaluationResult,
    ) -> ReflectionResult:
        """Analyze execution trace and evaluation to record what worked and what failed."""
        self.last_llm_calls = 0

        # Deterministic fast-path for simple tool-only or failed runs
        if not evaluation.task_succeeded or all(
            r.action_type == "tool" for r in step_results
        ):
            return ReflectionResult(
                what_worked=[
                    f"Step {r.step_id}: {r.description}" for r in step_results if r.success
                ],
                what_failed=[
                    f"Step {r.step_id}: {r.error}" for r in step_results if not r.success
                ],
                improvement_notes=list(evaluation.issues),
            )

        trace = "\n".join(
            f"Step {r.step_id} ({'OK' if r.success else 'FAIL'}): {r.description} | "
            f"{r.output if r.success else r.error}"
            for r in step_results
        )
        prompt = (
            f"Goal: {goal}\n"
            f"Evaluation: succeeded={evaluation.task_succeeded}, summary={evaluation.summary}\n"
            f"Execution Trace:\n{trace}\n\n"
            "Respond ONLY with JSON: "
            '{"what_worked": ["..."], "what_failed": ["..."], "improvement_notes": ["..."]}'
        )
        self.last_llm_calls = 1
        try:
            resp = self._llm.generate(
                prompt=prompt,
                system_prompt="You are EvoAgent AI's Reflection Component. Be concise and factual.",
                temperature=0.1,
                json_mode=True,
            )
            parsed = extract_json_object(resp.content)
            if parsed:
                return ReflectionResult(
                    what_worked=[str(x) for x in parsed.get("what_worked", []) if x],
                    what_failed=[str(x) for x in parsed.get("what_failed", []) if x],
                    improvement_notes=[
                        str(x) for x in parsed.get("improvement_notes", []) if x
                    ],
                )
        except LLMProviderError as exc:
            logger.warning("Reflection LLM call failed, using deterministic summary: %s", exc)
        except Exception as exc:
            logger.warning("Reflection parse fallback: %s", exc)

        return ReflectionResult(
            what_worked=[
                f"Step {r.step_id}: {r.description}" for r in step_results if r.success
            ],
            what_failed=[
                f"Step {r.step_id}: {r.error}" for r in step_results if not r.success
            ],
            improvement_notes=list(evaluation.issues),
        )
