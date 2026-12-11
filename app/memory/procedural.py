"""PostgreSQL-backed Procedural Memory using versioned LearningVersionModel records."""

from abc import abstractmethod
from datetime import datetime
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import LearningVersionModel
from app.memory.base import BaseMemoryStore, MemoryItem, MemoryQuery

logger = get_logger(__name__)

ARTIFACT_TYPE_PROCEDURE = "procedure"

_STOPWORDS: Set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "how", "i", "in", "is", "it", "of", "on", "or", "that", "the",
    "this", "to", "use", "with", "what", "when", "where", "which",
}


def _normalize_tokens(text: str) -> Set[str]:
    """Normalize text into lowercase alphanumeric keyword tokens."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if len(w) >= 2 and w not in _STOPWORDS}


class ProcedureTemplate(BaseModel):
    """Versioned reusable declarative procedure template."""

    id: Optional[str] = None
    user_id: Optional[str] = None
    is_global: bool = False
    procedure_key: str = Field(..., min_length=1, max_length=128)
    version: int = 1
    description: str = Field(..., min_length=1, max_length=2000)
    steps_template: List[str] = Field(default_factory=list)
    success_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    usage_count: int = Field(default=0, ge=0)
    success_count: int = Field(default=0, ge=0)
    failure_count: int = Field(default=0, ge=0)
    confidence_score: float = Field(default=0.5, ge=0.0, le=1.0)
    required_tools: List[str] = Field(default_factory=list)
    is_unreliable: bool = False
    provenance: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    is_approved: bool = True
    parent_version_id: Optional[str] = None
    rollback_reason: Optional[str] = None
    created_at: Optional[datetime] = None


class ProceduralMemoryInterface(BaseMemoryStore):
    """Interface for procedural memory."""

    @abstractmethod
    def register_procedure(self, procedure: ProcedureTemplate) -> str:
        """Store a new versioned procedure."""

    @abstractmethod
    def find_matching_procedures(self, goal: str, limit: int = 3) -> List[ProcedureTemplate]:
        """Find reusable approved procedures relevant to a goal."""


class PostgresProceduralMemory(ProceduralMemoryInterface):
    """PostgreSQL-backed procedural memory using LearningVersionModel."""

    def __init__(self, db: Session) -> None:
        self._db = db

    @staticmethod
    def _to_template(row: LearningVersionModel) -> ProcedureTemplate:
        payload = row.payload_json or {}
        return ProcedureTemplate(
            id=row.id,
            user_id=row.user_id,
            is_global=row.is_global,
            procedure_key=row.artifact_key,
            version=row.version,
            description=str(payload.get("description", "")),
            steps_template=[str(s) for s in payload.get("steps_template", [])],
            success_rate=float(payload.get("success_rate", 0.0)),
            usage_count=int(payload.get("usage_count", 0)),
            success_count=int(payload.get("success_count", 0)),
            failure_count=int(payload.get("failure_count", 0)),
            confidence_score=float(
                row.confidence_score if row.confidence_score is not None else 0.5
            ),
            required_tools=[str(t) for t in (payload.get("required_tools") or [])],
            is_unreliable=bool(payload.get("is_unreliable", False)),
            provenance=dict(payload.get("provenance") or {}),
            is_active=row.is_active,
            is_approved=bool(payload.get("is_approved", True)),
            parent_version_id=row.parent_version_id,
            rollback_reason=row.rollback_reason,
            created_at=row.created_at,
        )

    def store(self, item: MemoryItem) -> str:
        key = item.metadata.get("procedure_key") or item.id
        steps = item.metadata.get("steps_template") or [item.content]
        proc = ProcedureTemplate(
            user_id=item.user_id,
            is_global=bool(item.metadata.get("is_global", False)),
            procedure_key=str(key),
            description=item.content,
            steps_template=[str(s) for s in steps],
            is_approved=bool(item.metadata.get("is_approved", False)),
            is_active=bool(item.metadata.get("is_active", True)),
        )
        return self.register_procedure(proc)

    def retrieve(self, query: MemoryQuery) -> List[MemoryItem]:
        matches = self.find_matching_procedures(
            goal=query.query_text,
            user_id=query.user_id,
            limit=query.top_k,
        )
        return [
            MemoryItem(
                id=m.id or f"{m.procedure_key}:v{m.version}",
                memory_type="procedural",
                content=f"{m.procedure_key} (v{m.version}): {m.description}",
                metadata=m.model_dump(),
            )
            for m in matches
        ]

    def clear(self, session_id: Optional[str] = None) -> int:
        # Procedural memory is global versioned knowledge; do not wipe on session clear
        return 0

    def register_procedure(self, procedure: ProcedureTemplate) -> str:
        """Register a new version of a procedure, preventing duplicate active versions."""
        try:
            existing_versions = (
                self._db.query(LearningVersionModel)
                .filter(
                    LearningVersionModel.artifact_type == ARTIFACT_TYPE_PROCEDURE,
                    LearningVersionModel.artifact_key == procedure.procedure_key,
                )
                .order_by(desc(LearningVersionModel.version))
                .all()
            )

            next_version = (existing_versions[0].version + 1) if existing_versions else 1
            active_row = next((r for r in existing_versions if r.is_active), None)
            parent_id = active_row.id if active_row else (
                existing_versions[0].id if existing_versions else None
            )

            if procedure.is_active:
                for row in existing_versions:
                    if row.is_active:
                        row.is_active = False

            new_row = LearningVersionModel(
                user_id=procedure.user_id,
                is_global=procedure.is_global,
                artifact_type=ARTIFACT_TYPE_PROCEDURE,
                artifact_key=procedure.procedure_key,
                version=next_version,
                parent_version_id=parent_id,
                payload_json={
                    "description": procedure.description,
                    "steps_template": procedure.steps_template,
                    "success_rate": procedure.success_rate,
                    "usage_count": procedure.usage_count,
                    "success_count": procedure.success_count,
                    "failure_count": procedure.failure_count,
                    "required_tools": procedure.required_tools,
                    "is_unreliable": procedure.is_unreliable,
                    "provenance": procedure.provenance,
                    "is_approved": procedure.is_approved,
                },
                confidence_score=procedure.confidence_score,
                is_active=procedure.is_active,
            )
            self._db.add(new_row)
            self._db.commit()
            self._db.refresh(new_row)
            logger.info(
                "Registered procedure: key=%s version=v%s active=%s approved=%s",
                new_row.artifact_key,
                new_row.version,
                new_row.is_active,
                procedure.is_approved,
            )
            return new_row.id
        except Exception as exc:
            self._db.rollback()
            logger.error("Failed to register procedure '%s': %s", procedure.procedure_key, exc)
            raise

    def find_matching_procedures(
        self,
        goal: str,
        user_id: Optional[str] = None,
        available_tools: Optional[Set[str]] = None,
        limit: int = 3,
        exclude_unreliable: bool = True,
    ) -> List[ProcedureTemplate]:
        """Context-aware matching against active, approved global or user-owned procedures."""
        goal_tokens = _normalize_tokens(goal)
        if not goal_tokens:
            return []

        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.artifact_type.in_([ARTIFACT_TYPE_PROCEDURE, "skill"]),
            LearningVersionModel.is_active.is_(True),
        )
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        else:
            q = q.filter(LearningVersionModel.is_global.is_(True))

        active_rows = q.all()

        scored: List[Tuple[float, ProcedureTemplate]] = []
        for row in active_rows:
            tpl = self._to_template(row)
            if not tpl.is_approved:
                continue
            if exclude_unreliable and (
                tpl.is_unreliable
                or tpl.failure_count > tpl.success_count
                or (tpl.usage_count >= 2 and tpl.success_rate < 0.4)
            ):
                continue
            if available_tools is not None and tpl.required_tools:
                if not set(tpl.required_tools).issubset(available_tools):
                    continue

            proc_text = f"{tpl.procedure_key.replace('_', ' ')} {tpl.description} {' '.join(tpl.steps_template)}"
            proc_tokens = _normalize_tokens(proc_text)
            if not proc_tokens:
                continue

            overlap = goal_tokens.intersection(proc_tokens)
            if not overlap:
                continue

            keyword_score = len(overlap) / max(len(goal_tokens), 1)
            combined_score = (
                (0.50 * keyword_score)
                + (0.25 * tpl.confidence_score)
                + (0.25 * tpl.success_rate)
            )
            scored.append((combined_score, tpl))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [tpl for _, tpl in scored[:limit]]

    def record_procedure_outcome(
        self,
        procedure_key: str,
        succeeded: bool,
        user_id: Optional[str] = None,
    ) -> Optional[ProcedureTemplate]:
        """Record separate success/failure evidence on an active procedure and adjust confidence."""
        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.artifact_type.in_([ARTIFACT_TYPE_PROCEDURE, "skill"]),
            LearningVersionModel.artifact_key == procedure_key,
            LearningVersionModel.is_active.is_(True),
        )
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.user_id == user_id,
                    LearningVersionModel.is_global.is_(True),
                )
            )
        row = q.order_by(desc(LearningVersionModel.version)).first()
        if row is None:
            return None

        payload = dict(row.payload_json or {})
        usage = int(payload.get("usage_count", 0)) + 1
        succ = int(payload.get("success_count", 0)) + (1 if succeeded else 0)
        fail = int(payload.get("failure_count", 0)) + (0 if succeeded else 1)
        rate = round(succ / usage, 4) if usage > 0 else 0.0

        current_conf = float(row.confidence_score if row.confidence_score is not None else 0.5)
        new_conf = min(0.95, current_conf + 0.05) if succeeded else max(0.05, current_conf - 0.12)
        is_unreliable = fail >= 2 and (fail > succ or rate < 0.4)

        payload["usage_count"] = usage
        payload["success_count"] = succ
        payload["failure_count"] = fail
        payload["success_rate"] = rate
        payload["is_unreliable"] = is_unreliable
        row.payload_json = payload
        row.confidence_score = round(new_conf, 4)
        self._db.commit()
        self._db.refresh(row)
        return self._to_template(row)

    def get_diagnostics(self, user_id: Optional[str], is_admin: bool = False) -> Dict[str, Any]:
        """Identify unreliable, repeatedly failing, conflicting, and obsolete procedures."""
        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.artifact_type.in_([ARTIFACT_TYPE_PROCEDURE, "skill"])
        )
        if not is_admin and user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.user_id == user_id,
                    LearningVersionModel.is_global.is_(True),
                )
            )
        rows = q.order_by(LearningVersionModel.artifact_key.asc(), desc(LearningVersionModel.version)).all()

        by_key: Dict[str, List[LearningVersionModel]] = {}
        for r in rows:
            by_key.setdefault(r.artifact_key, []).append(r)

        unreliable: List[Dict[str, Any]] = []
        obsolete: List[Dict[str, Any]] = []
        conflicting: List[Dict[str, Any]] = []
        healthy: List[Dict[str, Any]] = []

        for key, versions in by_key.items():
            active_versions = [v for v in versions if v.is_active]
            if len(active_versions) > 1:
                conflicting.append({"procedure_key": key, "active_version_count": len(active_versions)})
            for v in versions:
                tpl = self._to_template(v)
                entry = {
                    "id": tpl.id,
                    "procedure_key": tpl.procedure_key,
                    "version": tpl.version,
                    "is_active": tpl.is_active,
                    "usage_count": tpl.usage_count,
                    "success_count": tpl.success_count,
                    "failure_count": tpl.failure_count,
                    "success_rate": tpl.success_rate,
                    "confidence_score": tpl.confidence_score,
                    "is_unreliable": tpl.is_unreliable,
                    "provenance": tpl.provenance,
                }
                if not tpl.is_active:
                    obsolete.append(entry)
                elif tpl.is_unreliable or tpl.failure_count >= 2:
                    unreliable.append(entry)
                else:
                    healthy.append(entry)

        return {
            "total_versions": len(rows),
            "healthy": healthy,
            "unreliable": unreliable,
            "conflicting": conflicting,
            "obsolete_count": len(obsolete),
        }

    def list_procedures(
        self,
        active_only: bool = False,
        user_id: Optional[str] = None,
    ) -> List[ProcedureTemplate]:
        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.artifact_type == ARTIFACT_TYPE_PROCEDURE
        )
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        if active_only:
            q = q.filter(LearningVersionModel.is_active.is_(True))
        rows = q.order_by(
            LearningVersionModel.artifact_key.asc(),
            desc(LearningVersionModel.version),
        ).all()
        return [self._to_template(r) for r in rows]

    def get_procedure_versions(
        self,
        procedure_key: str,
        user_id: Optional[str] = None,
    ) -> List[ProcedureTemplate]:
        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.artifact_type == ARTIFACT_TYPE_PROCEDURE,
            LearningVersionModel.artifact_key == procedure_key,
        )
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        rows = q.order_by(desc(LearningVersionModel.version)).all()
        return [self._to_template(r) for r in rows]

    def set_procedure_active(
        self,
        procedure_key: str,
        is_active: bool,
        version: Optional[int] = None,
    ) -> Optional[ProcedureTemplate]:
        """Activate or deactivate a procedure version while enforcing single active version."""
        try:
            rows = (
                self._db.query(LearningVersionModel)
                .filter(
                    LearningVersionModel.artifact_type == ARTIFACT_TYPE_PROCEDURE,
                    LearningVersionModel.artifact_key == procedure_key,
                )
                .order_by(desc(LearningVersionModel.version))
                .all()
            )
            if not rows:
                return None

            target = (
                next((r for r in rows if r.version == version), None)
                if version is not None
                else rows[0]
            )
            if target is None:
                return None

            if is_active:
                for row in rows:
                    row.is_active = row.id == target.id
            else:
                target.is_active = False

            self._db.commit()
            self._db.refresh(target)
            logger.info(
                "Updated procedure active state: key=%s version=v%s is_active=%s",
                target.artifact_key,
                target.version,
                target.is_active,
            )
            return self._to_template(target)
        except Exception as exc:
            self._db.rollback()
            logger.error("Failed to update active state for '%s': %s", procedure_key, exc)
            raise

    def rollback_procedure(
        self,
        procedure_key: str,
        target_version: Optional[int] = None,
        reason: str = "Manual rollback",
    ) -> Optional[ProcedureTemplate]:
        """Rollback an active procedure to its parent version or a specified earlier version."""
        try:
            rows = (
                self._db.query(LearningVersionModel)
                .filter(
                    LearningVersionModel.artifact_type == ARTIFACT_TYPE_PROCEDURE,
                    LearningVersionModel.artifact_key == procedure_key,
                )
                .order_by(desc(LearningVersionModel.version))
                .all()
            )
            if not rows:
                return None

            active_row = next((r for r in rows if r.is_active), rows[0])
            target_row: Optional[LearningVersionModel] = None

            if target_version is not None:
                target_row = next((r for r in rows if r.version == target_version), None)
            elif active_row.parent_version_id:
                target_row = next(
                    (r for r in rows if r.id == active_row.parent_version_id), None
                )
            else:
                # Fallback to the most recent older version
                older = [r for r in rows if r.version < active_row.version]
                target_row = older[0] if older else None

            if target_row is None:
                return None

            active_row.is_active = False
            active_row.rollback_reason = reason
            for row in rows:
                if row.id == target_row.id:
                    row.is_active = True

            self._db.commit()
            self._db.refresh(target_row)
            logger.info(
                "Rolled back procedure: key=%s from_v%s to_v%s",
                procedure_key,
                active_row.version,
                target_row.version,
            )
            return self._to_template(target_row)
        except Exception as exc:
            self._db.rollback()
            logger.error("Failed to rollback procedure '%s': %s", procedure_key, exc)
            raise

    def record_procedure_outcome(self, procedure_key: str, succeeded: bool) -> None:
        """Update usage and success statistics for the active version of a reused procedure."""
        try:
            row = (
                self._db.query(LearningVersionModel)
                .filter(
                    LearningVersionModel.artifact_type == ARTIFACT_TYPE_PROCEDURE,
                    LearningVersionModel.artifact_key == procedure_key,
                    LearningVersionModel.is_active.is_(True),
                )
                .first()
            )
            if not row:
                return

            payload: Dict[str, Any] = dict(row.payload_json or {})
            usage_count = int(payload.get("usage_count", 0)) + 1
            success_count = int(payload.get("success_count", 0)) + (1 if succeeded else 0)
            success_rate = round(success_count / usage_count, 4)

            payload["usage_count"] = usage_count
            payload["success_count"] = success_count
            payload["success_rate"] = success_rate
            row.payload_json = payload
            # Gently adjust confidence toward observed success rate
            row.confidence_score = round((0.4 * (row.confidence_score or 0.5)) + (0.6 * success_rate), 4)
            self._db.commit()
        except Exception as exc:
            self._db.rollback()
            logger.warning("Failed to record outcome for procedure '%s': %s", procedure_key, exc)

    def get_stats(self, user_id: Optional[str] = None) -> Dict[str, int]:
        q = self._db.query(LearningVersionModel).filter(
            LearningVersionModel.artifact_type == ARTIFACT_TYPE_PROCEDURE
        )
        if user_id is not None:
            q = q.filter(
                or_(
                    LearningVersionModel.is_global.is_(True),
                    LearningVersionModel.user_id == user_id,
                )
            )
        rows = q.all()
        keys = {r.artifact_key for r in rows}
        active_count = sum(1 for r in rows if r.is_active)
        return {
            "total_versions": len(rows),
            "unique_procedures": len(keys),
            "active_procedures": active_count,
        }
