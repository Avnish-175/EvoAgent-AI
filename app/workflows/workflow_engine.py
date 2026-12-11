"""WorkflowEngine: deterministic, bounded, HITL-safe execution of declarative workflows."""

from datetime import datetime, timezone
import time
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import WorkflowExecutionModel
from app.services.approval_service import ApprovalService
from app.tools.registry import ToolRegistry
from app.workflows.workflow_schema import (
    WorkflowDefinitionSchema,
    validate_workflow_definition,
)

logger = get_logger(__name__)


class WorkflowEngine:
    """Executes validated declarative workflows with dependency checking and approval gating."""

    def __init__(
        self,
        db: Session,
        tool_registry: ToolRegistry,
        settings: Settings,
    ) -> None:
        self._db = db
        self._tools = tool_registry
        self._settings = settings

    @staticmethod
    def _resolve_params(
        raw_params: Dict[str, Any],
        inputs: Dict[str, Any],
        step_outputs: Dict[int, Any],
    ) -> Dict[str, Any]:
        """Substitute simple string placeholders like {{input.key}} or {{step_1.output}}."""
        resolved: Dict[str, Any] = {}
        for k, v in (raw_params or {}).items():
            if isinstance(v, str):
                text = v
                for in_k, in_v in inputs.items():
                    text = text.replace(f"{{{{input.{in_k}}}}}", str(in_v))
                for sid, sout in step_outputs.items():
                    text = text.replace(f"{{{{step_{sid}.output}}}}", str(sout)[:1000])
                resolved[k] = text
            else:
                resolved[k] = v
        return resolved

    def execute(
        self,
        workflow_id: str,
        workflow_version: int,
        user_id: str,
        definition: WorkflowDefinitionSchema,
        inputs: Dict[str, Any],
    ) -> WorkflowExecutionModel:
        ordered_steps = validate_workflow_definition(definition, self._tools)
        started_at = datetime.now(timezone.utc)
        start_perf = time.perf_counter()

        exec_row = WorkflowExecutionModel(
            workflow_id=workflow_id,
            workflow_version=workflow_version,
            user_id=user_id,
            status="running",
            inputs_json=inputs or {},
        )
        self._db.add(exec_row)
        self._db.commit()
        self._db.refresh(exec_row)

        step_results: List[Dict[str, Any]] = []
        step_outputs: Dict[int, Any] = {}
        failed_steps: set[int] = set()
        tool_calls_used = 0
        final_status = "completed"
        error_msg: Optional[str] = None

        max_dur = min(definition.max_duration_seconds, self._settings.workflow_max_duration_seconds)

        for step in ordered_steps:
            elapsed = time.perf_counter() - start_perf
            if elapsed > max_dur:
                final_status = "failed"
                error_msg = f"Workflow exceeded max duration ({max_dur}s)."
                break

            if any(dep in failed_steps for dep in step.depends_on):
                failed_steps.add(step.step_id)
                step_results.append(
                    {
                        "step_id": step.step_id,
                        "name": step.name,
                        "tool_name": step.tool_name,
                        "status": "skipped",
                        "error": f"Dependency {step.depends_on} failed.",
                    }
                )
                if step.required:
                    final_status = "failed"
                    error_msg = f"Required step {step.step_id} skipped due to failed dependency."
                    break
                continue

            if tool_calls_used >= self._settings.workflow_max_tool_calls:
                final_status = "failed"
                error_msg = f"Exceeded workflow_max_tool_calls ({self._settings.workflow_max_tool_calls})."
                break

            params = self._resolve_params(step.params, inputs or {}, step_outputs)
            if step.operation and "operation" not in params:
                params["operation"] = step.operation

            tool_calls_used += 1
            res = self._tools.execute_tool(
                tool_name=step.tool_name,
                params=params,
                approved=False,  # Never bypass HITL approval!
                user_id=user_id,
            )

            if res.requires_approval:
                ApprovalService(self._db, self._tools).create_approval_request(
                    user_id=user_id,
                    tool_name=step.tool_name,
                    action_description=f"Workflow '{workflow_id}' step {step.step_id}: {step.name}",
                    arguments=params,
                    step_id=step.step_id,
                    expires_minutes=self._settings.approval_expiration_minutes,
                    idempotency_key=f"wf_exec:{exec_row.id}:step:{step.step_id}",
                )
                step_results.append(
                    {
                        "step_id": step.step_id,
                        "name": step.name,
                        "tool_name": step.tool_name,
                        "status": "awaiting_approval",
                    }
                )
                final_status = "awaiting_approval"
                break

            if res.success:
                step_outputs[step.step_id] = res.output
                step_results.append(
                    {
                        "step_id": step.step_id,
                        "name": step.name,
                        "tool_name": step.tool_name,
                        "status": "completed",
                        "duration_ms": res.duration_ms,
                        "output": str(res.output)[:1000],
                    }
                )
            else:
                failed_steps.add(step.step_id)
                step_results.append(
                    {
                        "step_id": step.step_id,
                        "name": step.name,
                        "tool_name": step.tool_name,
                        "status": "failed",
                        "error": res.error,
                    }
                )
                if step.required:
                    final_status = "failed"
                    error_msg = f"Required step {step.step_id} failed: {res.error}"
                    break

        outputs: Dict[str, Any] = {}
        for out_key, expr in (definition.output_mapping or {}).items():
            outputs[out_key] = self._resolve_params({"v": expr}, inputs or {}, step_outputs)["v"]
        if not outputs and step_outputs:
            last_sid = max(step_outputs.keys())
            outputs["last_output"] = str(step_outputs[last_sid])[:1000]

        exec_row.status = final_status
        exec_row.step_results_json = step_results
        exec_row.outputs_json = outputs
        exec_row.error_message = error_msg
        exec_row.completed_at = datetime.now(timezone.utc)
        exec_row.duration_seconds = round(time.perf_counter() - start_perf, 3)

        self._db.commit()
        self._db.refresh(exec_row)
        return exec_row
