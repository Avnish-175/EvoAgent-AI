"""Result Evaluator: verifies whether the task actually succeeded based on execution evidence."""

from typing import List

from app.agent.state import EvaluationResult, StepExecutionRecord
from app.agent.utils import extract_json_object
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMProviderError

logger = get_logger(__name__)


class ResultEvaluator:
    """Evaluates step outcomes and final response honestly."""

    def __init__(self, llm: BaseLLMProvider) -> None:
        self._llm = llm

    def evaluate(
        self,
        goal: str,
        step_results: List[StepExecutionRecord],
        final_response: str,
    ) -> EvaluationResult:
        """Assess task success. Never reports success if any step failed."""
        failed_steps = [r for r in step_results if not r.success]
        if not step_results:
            return EvaluationResult(
                task_succeeded=False,
                confidence=1.0,
                summary="No execution steps were completed.",
                issues=["Empty execution trace."],
            )

        if failed_steps:
            issues = [
                f"Step {r.step_id} ({r.tool_name or r.action_type}) failed: {r.error}"
                for r in failed_steps
            ]
            return EvaluationResult(
                task_succeeded=False,
                confidence=0.95,
                summary="Task did not fully succeed because one or more steps failed.",
                issues=issues,
            )

        steps_text = "\n".join(
            f"Step {r.step_id}: {r.description} -> {r.output}" for r in step_results
        )
        prompt = (
            f"Goal: {goal}\n\n"
            f"Steps:\n{steps_text}\n\n"
            f"Final Response:\n{final_response}\n\n"
            "Evaluate if the final response accurately satisfies the goal. "
            'Respond ONLY with JSON: {"task_succeeded": true|false, "confidence": 0.0-1.0, '
            '"summary": "...", "issues": []}'
        )
        try:
            resp = self._llm.generate(
                prompt=prompt,
                system_prompt="You are a strict Result Evaluator. Respond only with valid JSON.",
                temperature=0.0,
                json_mode=True,
            )
            parsed = extract_json_object(resp.content)
            if parsed and isinstance(parsed.get("task_succeeded"), bool):
                confidence = float(parsed.get("confidence", 0.7))
                confidence = max(0.0, min(1.0, confidence))
                return EvaluationResult(
                    task_succeeded=parsed["task_succeeded"],
                    confidence=confidence,
                    summary=str(parsed.get("summary", "Evaluation completed.")),
                    issues=[str(i) for i in parsed.get("issues", []) if i],
                )
        except LLMProviderError as exc:
            logger.warning("Evaluator LLM call failed, using deterministic check: %s", exc)
        except Exception as exc:
            logger.warning("Evaluator parse fallback: %s", exc)

        # Deterministic fallback when all steps succeeded
        return EvaluationResult(
            task_succeeded=bool(final_response.strip()),
            confidence=0.75,
            summary="All planned steps executed without errors.",
            issues=[],
        )
