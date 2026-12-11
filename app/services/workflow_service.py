"""WorkflowService: user-owned declarative workflow CRUD, versioning, rollback, and execution."""

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import (
    WorkflowExecutionModel,
    WorkflowModel,
    WorkflowVersionModel,
)
from app.tools.registry import ToolRegistry
from app.workflows.workflow_engine import WorkflowEngine
from app.workflows.workflow_schema import (
    WorkflowCreateRequest,
    WorkflowDefinitionSchema,
    WorkflowUpdateRequest,
    validate_workflow_definition,
)

logger = get_logger(__name__)


class WorkflowNotFoundError(Exception):
    """Raised when a workflow does not exist."""


class WorkflowAccessDeniedError(Exception):
    """Raised when a user accesses another user's private workflow."""


class WorkflowStateError(Exception):
    """Raised on invalid workflow approval or rollback state."""


class WorkflowService:
    """Manages versioned, user-isolated workflows."""

    def __init__(
        self,
        db: Session,
        tool_registry: ToolRegistry,
        settings: Settings,
    ) -> None:
        self._db = db
        self._tools = tool_registry
        self._settings = settings

    def create_workflow(
        self,
        user_id: str,
        payload: WorkflowCreateRequest,
        is_learned: bool = False,
        is_approved: bool = True,
    ) -> Tuple[WorkflowModel, WorkflowVersionModel]:
        validate_workflow_definition(payload.definition, self._tools)

        wf = WorkflowModel(
            user_id=user_id,
            name=payload.name.strip(),
            description=payload.description.strip(),
            current_version=1,
            is_active=is_approved,
            is_learned=is_learned,
            is_approved=is_approved,
        )
        self._db.add(wf)
        self._db.flush()

        ver = WorkflowVersionModel(
            workflow_id=wf.id,
            version=1,
            definition_json=payload.definition.model_dump(),
            is_active=True,
        )
        self._db.add(ver)
        self._db.commit()
        self._db.refresh(wf)
        self._db.refresh(ver)
        return wf, ver

    def get_workflow(
        self, workflow_id: str, user_id: str
    ) -> Tuple[WorkflowModel, Optional[WorkflowVersionModel]]:
        wf = self._db.query(WorkflowModel).filter(WorkflowModel.id == workflow_id).first()
        if not wf:
            raise WorkflowNotFoundError(f"Workflow '{workflow_id}' not found.")
        if wf.user_id != user_id:
            raise WorkflowAccessDeniedError("Access denied to the requested workflow.")

        active_ver = (
            self._db.query(WorkflowVersionModel)
            .filter(
                WorkflowVersionModel.workflow_id == wf.id,
                WorkflowVersionModel.is_active.is_(True),
            )
            .first()
        )
        return wf, active_ver

    def list_workflows(
        self, user_id: str, limit: int = 25, offset: int = 0
    ) -> List[WorkflowModel]:
        return (
            self._db.query(WorkflowModel)
            .filter(WorkflowModel.user_id == user_id)
            .order_by(desc(WorkflowModel.updated_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

    def update_workflow(
        self,
        workflow_id: str,
        user_id: str,
        payload: WorkflowUpdateRequest,
    ) -> Tuple[WorkflowModel, WorkflowVersionModel]:
        wf, prev_ver = self.get_workflow(workflow_id, user_id=user_id)
        validate_workflow_definition(payload.definition, self._tools)

        versions = (
            self._db.query(WorkflowVersionModel)
            .filter(WorkflowVersionModel.workflow_id == wf.id)
            .order_by(desc(WorkflowVersionModel.version))
            .all()
        )
        next_ver_num = (versions[0].version + 1) if versions else 1
        for v in versions:
            v.is_active = False

        new_ver = WorkflowVersionModel(
            workflow_id=wf.id,
            version=next_ver_num,
            parent_version_id=prev_ver.id if prev_ver else None,
            definition_json=payload.definition.model_dump(),
            is_active=True,
        )
        self._db.add(new_ver)

        if payload.description:
            wf.description = payload.description.strip()
        wf.current_version = next_ver_num

        self._db.commit()
        self._db.refresh(wf)
        self._db.refresh(new_ver)
        return wf, new_ver

    def rollback_workflow(
        self,
        workflow_id: str,
        user_id: str,
        target_version: Optional[int] = None,
        reason: str = "Manual rollback",
    ) -> Tuple[WorkflowModel, WorkflowVersionModel]:
        wf, active_ver = self.get_workflow(workflow_id, user_id=user_id)
        versions = (
            self._db.query(WorkflowVersionModel)
            .filter(WorkflowVersionModel.workflow_id == wf.id)
            .order_by(desc(WorkflowVersionModel.version))
            .all()
        )
        target: Optional[WorkflowVersionModel] = None
        if target_version is not None:
            target = next((v for v in versions if v.version == target_version), None)
        elif active_ver and active_ver.parent_version_id:
            target = next(
                (v for v in versions if v.id == active_ver.parent_version_id), None
            )
        else:
            older = [v for v in versions if active_ver and v.version < active_ver.version]
            target = older[0] if older else None

        if not target:
            raise WorkflowStateError("No earlier workflow version available for rollback.")

        if active_ver:
            active_ver.is_active = False
            active_ver.rollback_reason = reason

        target.is_active = True
        wf.current_version = target.version

        self._db.commit()
        self._db.refresh(wf)
        self._db.refresh(target)
        return wf, target

    def execute_workflow(
        self,
        workflow_id: str,
        user_id: str,
        inputs: Dict[str, Any],
    ) -> WorkflowExecutionModel:
        wf, active_ver = self.get_workflow(workflow_id, user_id=user_id)
        if not wf.is_approved or not wf.is_active or active_ver is None:
            raise WorkflowStateError(
                "Workflow must be approved and active before execution."
            )

        definition = WorkflowDefinitionSchema(**active_ver.definition_json)
        engine = WorkflowEngine(self._db, self._tools, self._settings)
        return engine.execute(
            workflow_id=wf.id,
            workflow_version=active_ver.version,
            user_id=user_id,
            definition=definition,
            inputs=inputs,
        )

    def list_executions(
        self, workflow_id: str, user_id: str, limit: int = 25
    ) -> List[WorkflowExecutionModel]:
        self.get_workflow(workflow_id, user_id=user_id)
        return (
            self._db.query(WorkflowExecutionModel)
            .filter(
                WorkflowExecutionModel.workflow_id == workflow_id,
                WorkflowExecutionModel.user_id == user_id,
            )
            .order_by(desc(WorkflowExecutionModel.started_at))
            .limit(limit)
            .all()
        )
