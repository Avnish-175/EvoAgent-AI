"""Task Executor: runs permitted plan steps using ToolRegistry and LLM reasoning."""

from typing import Any, Dict, List, Optional

from app.agent.state import PlanStep, StepExecutionRecord
from app.core.logging import get_logger
from app.llm.base import BaseLLMProvider, LLMProviderError
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)


class TaskExecutor:
    """Executes each step of a validated plan without bypassing safety policies."""

    def __init__(
        self,
        llm: BaseLLMProvider,
        tool_registry: ToolRegistry,
        max_tool_calls: int = 12,
        max_retries: int = 1,
    ) -> None:
        self._llm = llm
        self._tools = tool_registry
        self._max_tool_calls = max_tool_calls
        self._max_retries = max(0, max_retries)

    def execute_plan(
        self,
        goal: str,
        plan: List[PlanStep],
        approved_external_tools: bool = False,
        user_id: Optional[str] = None,
    ) -> List[StepExecutionRecord]:
        """Execute plan steps sequentially, honoring dependencies, tool call budgets, and retries."""
        records: List[StepExecutionRecord] = []
        prior_outputs: List[str] = []
        completed_map: Dict[int, StepExecutionRecord] = {}
        tool_calls_used = 0

        for step in plan:
            # Check explicit step dependencies
            failed_deps = [
                dep_id
                for dep_id in (step.depends_on or [])
                if dep_id not in completed_map or not completed_map[dep_id].success
            ]
            if failed_deps:
                rec = StepExecutionRecord(
                    step_id=step.step_id,
                    description=step.description,
                    action_type=step.action_type,
                    tool_name=step.tool_name,
                    success=False,
                    skipped=True,
                    error=f"Skipped because required dependency step(s) {failed_deps} failed.",
                )
                records.append(rec)
                completed_map[step.step_id] = rec
                continue

            if step.action_type == "tool" and step.tool_name:
                if tool_calls_used >= self._max_tool_calls:
                    rec = StepExecutionRecord(
                        step_id=step.step_id,
                        description=step.description,
                        action_type=step.action_type,
                        tool_name=step.tool_name,
                        success=False,
                        error=f"Exceeded max_tool_calls budget ({self._max_tool_calls}).",
                    )
                    records.append(rec)
                    completed_map[step.step_id] = rec
                    continue

                tool_res = None
                for attempt in range(self._max_retries + 1):
                    tool_calls_used += 1
                    tool_res = self._tools.execute_tool(
                        tool_name=step.tool_name,
                        params=step.tool_params,
                        approved=approved_external_tools,
                        user_id=user_id,
                    )
                    if tool_res.success or tool_res.requires_approval:
                        break
                    if attempt < self._max_retries and tool_calls_used < self._max_tool_calls:
                        logger.info(
                            "Retrying failed tool step %s (%s), attempt %s",
                            step.step_id,
                            step.tool_name,
                            attempt + 2,
                        )
                    else:
                        break

                assert tool_res is not None
                record = StepExecutionRecord(
                    step_id=step.step_id,
                    description=step.description,
                    action_type=step.action_type,
                    tool_name=step.tool_name,
                    success=tool_res.success,
                    output=tool_res.output,
                    error=tool_res.error,
                    requires_approval=tool_res.requires_approval,
                    duration_ms=tool_res.duration_ms,
                )
                records.append(record)
                completed_map[step.step_id] = record
                if tool_res.success:
                    bounded = str(tool_res.output)[:1500]
                    prior_outputs.append(f"Step {step.step_id} ({step.tool_name}): {bounded}")
                else:
                    prior_outputs.append(f"Step {step.step_id} ({step.tool_name}) FAILED: {tool_res.error}")
                    if tool_res.requires_approval:
                        logger.info("Stopping execution: step %s requires approval.", step.step_id)
                        break
            else:
                record = self._execute_reasoning_step(goal, step, prior_outputs)
                records.append(record)
                completed_map[step.step_id] = record
                if record.success:
                    prior_outputs.append(f"Step {step.step_id} (reasoning): {record.output}")
                else:
                    prior_outputs.append(f"Step {step.step_id} (reasoning) FAILED: {record.error}")

        return records

    def _execute_reasoning_step(
        self,
        goal: str,
        step: PlanStep,
        prior_outputs: List[str],
    ) -> StepExecutionRecord:
        context_block = "\n".join(prior_outputs) if prior_outputs else "None yet."
        prompt = (
            f"Overall Goal: {goal}\n"
            f"Current Step ({step.step_id}): {step.description}\n\n"
            f"Previous Step Results:\n{context_block}\n\n"
            "Provide a clear, accurate result for this step. "
            "If previous steps failed, acknowledge the failure honestly."
        )
        try:
            resp = self._llm.generate(
                prompt=prompt,
                system_prompt="You are EvoAgent AI executing a reasoning step. Be concise, factual, and honest.",
            )
            return StepExecutionRecord(
                step_id=step.step_id,
                description=step.description,
                action_type="reasoning",
                success=True,
                output=resp.content,
            )
        except LLMProviderError as exc:
            logger.error("Reasoning step %s failed: %s", step.step_id, exc)
            return StepExecutionRecord(
                step_id=step.step_id,
                description=step.description,
                action_type="reasoning",
                success=False,
                error=str(exc),
            )

    def synthesize_final_response(
        self,
        goal: str,
        records: List[StepExecutionRecord],
    ) -> str:
        """Synthesize a final user-facing response grounded in actual step outputs."""
        if not records:
            return "No steps were executed."

        summary_lines = []
        for r in records:
            status = "SUCCESS" if r.success else "FAILED"
            detail = str(r.output)[:1500] if r.success else r.error
            summary_lines.append(f"- Step {r.step_id} [{status}] ({r.description}): {detail}")

        prompt = (
            f"User Goal: {goal}\n\n"
            f"Executed Steps:\n" + "\n".join(summary_lines) + "\n\n"
            "Write a clear, helpful final response to the user based ONLY on the executed steps above. "
            "If any step failed, clearly state what failed and do NOT pretend it succeeded."
        )
        try:
            resp = self._llm.generate(
                prompt=prompt,
                system_prompt="You are EvoAgent AI. Never fabricate results or hide failures.",
            )
            return resp.content
        except LLMProviderError:
            # Deterministic fallback if synthesis LLM call fails
            return "\n".join(summary_lines)
