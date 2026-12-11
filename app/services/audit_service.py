"""AuditService: immutable, secret-scrubbed security and operational audit logging."""

from typing import Any, Dict, List, Optional, Set, Tuple
import uuid

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import AuditLogModel

logger = get_logger(__name__)

_SECRET_KEYS: Set[str] = {
    "password",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "secret",
    "secret_key",
    "api_key",
    "operator_api_key",
    "authorization",
    "cookie",
}


def scrub_metadata(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Recursively remove or redact sensitive keys before persisting audit metadata."""
    if not data or not isinstance(data, dict):
        return {}
    cleaned: Dict[str, Any] = {}
    for k, v in data.items():
        if str(k).lower() in _SECRET_KEYS:
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, dict):
            cleaned[k] = scrub_metadata(v)
        elif isinstance(v, list):
            cleaned[k] = [
                scrub_metadata(item) if isinstance(item, dict) else item for item in v[:20]
            ]
        else:
            cleaned[k] = v
    return cleaned


class AuditService:
    """Persists immutable security and approval audit events."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def record_event(
        self,
        event_type: str,
        resource_type: str,
        action: str,
        outcome: str,
        actor_user_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        commit: bool = True,
    ) -> AuditLogModel:
        """Persist an audit event with scrubbed metadata."""
        entry = AuditLogModel(
            actor_user_id=actor_user_id,
            event_type=event_type,
            resource_type=resource_type,
            resource_id=resource_id,
            action=action,
            outcome=outcome,
            correlation_id=correlation_id or str(uuid.uuid4()),
            metadata_json=scrub_metadata(metadata),
        )
        self._db.add(entry)
        if commit:
            self._db.commit()
            self._db.refresh(entry)
        logger.info(
            "Audit event: type=%s resource=%s:%s action=%s outcome=%s actor=%s",
            event_type,
            resource_type,
            resource_id,
            action,
            outcome,
            actor_user_id,
        )
        return entry

    def list_events(
        self,
        actor_user_id: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[AuditLogModel], int]:
        q = self._db.query(AuditLogModel)
        if actor_user_id is not None:
            q = q.filter(AuditLogModel.actor_user_id == actor_user_id)
        if event_type:
            q = q.filter(AuditLogModel.event_type == event_type)
        total = q.count()
        items = (
            q.order_by(desc(AuditLogModel.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )
        return items, int(total)
