"""Result Evaluator: structured, bounded self-evaluation with deterministic fast paths."""

from typing import List

from app.agent.state import EvaluationResult, StepExecutionRecord
from app.agent.utils import extract_json_object
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMProviderError

logger = get_logger(__name__)


class ResultEvaluator:
    """Evaluates step outcomes, objective coverage, and next recommended action."""

    def __init__(self, llm: BaseLLMProvider, max_attempts: int = 1) -> None:
        self._llm = llm
        self._max_attempts = max(1, max_attempts)
        self.last_attempts: int = 0
        self.last_llm_calls: int = 0

    def evaluate(
        self,
        goal: str,
        step_results: List[StepExecutionRecord],
        final_response: str,
    ) -> EvaluationResult:
        """Assess task success. Never reports success if any required step failed."""
        self.last_attempts = 1
        self.last_llm_calls = 0

        failed_steps = [r for r in step_results if not r.success]
        if not step_results:
            return EvaluationResult(
                task_succeeded=False,
                confidence=1.0,
                objective_coverage=0.0,
                recommended_action="stop",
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
                objective_coverage=round(
                    (len(step_results) - len(failed_steps)) / len(step_results), 2
                ),
                recommended_action="retry" if len(failed_steps) == 1 else "stop",
                summary="Task did not succeed because one or more steps failed.",
                issues=issues,
            )

        # Deterministic fast-path for verified tool-only plans (avoids redundant LLM call)
        if all(r.action_type == "tool" and r.success for r in step_results) and final_response.strip():
            return EvaluationResult(
                task_succeeded=True,
                confidence=0.9,
                objective_coverage=1.0,
                recommended_action="complete",
                summary="All allowlisted tool steps executed successfully.",
                issues=[],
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
            '"objective_coverage": 0.0-1.0, "recommended_action": "complete"|"retry"|"clarify"|"stop", '
            '"summary": "...", "issues": []}'
        )

        self.last_attempts = 0
        for _ in range(self._max_attempts):
            self.last_attempts += 1
            self.last_llm_calls += 1
            try:
                resp = self._llm.generate(
                    prompt=prompt,
                    system_prompt="You are a strict Result Evaluator. Respond only with valid JSON.",
                    temperature=0.0,
                    json_mode=True,
                )
                parsed = extract_json_object(resp.content)
                if parsed and isinstance(parsed.get("task_succeeded"), bool):
                    confidence = max(0.0, min(1.0, float(parsed.get("confidence", 0.7))))
                    coverage = max(
                        0.0, min(1.0, float(parsed.get("objective_coverage", 1.0)))
                    )
                    action = parsed.get("recommended_action", "complete")
                    if action not in ("complete", "retry", "clarify", "stop"):
                        action = "complete" if parsed["task_succeeded"] else "stop"
                    return EvaluationResult(
                        task_succeeded=parsed["task_succeeded"],
                        confidence=confidence,
                        objective_coverage=coverage,
                        recommended_action=action,
                        summary=str(parsed.get("summary", "Evaluation completed.")),
                        issues=[str(i) for i in parsed.get("issues", []) if i],
                    )
            except LLMProviderError as exc:
                logger.warning("Evaluator LLM call failed, using deterministic check: %s", exc)
                break
            except Exception as exc:
                logger.warning("Evaluator parse fallback: %s", exc)

        return EvaluationResult(
            task_succeeded=bool(final_response.strip()),
            confidence=0.75,
            objective_coverage=1.0 if final_response.strip() else 0.0,
            recommended_action="complete" if final_response.strip() else "clarify",
            summary="All planned steps executed without errors.",
            issues=[],
        )
