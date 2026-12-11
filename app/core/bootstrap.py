"""Safe initial administrator bootstrap utility (never exposes admin creation to public API)."""

import sys
from typing import Tuple

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.security import hash_password
from app.db.models import UserModel
from app.db.session import SessionLocal
from app.services.audit_service import AuditService

logger = get_logger(__name__)


def bootstrap_initial_admin(db: Session, settings: Settings) -> Tuple[bool, str]:
    """Create the initial admin account from env vars if no admin exists yet."""
    existing_admin = (
        db.query(UserModel).filter(UserModel.role == "admin").first()
    )
    if existing_admin:
        return False, "An administrator account already exists."

    email = settings.initial_admin_email.strip().lower()
    username = settings.initial_admin_username.strip()
    password = settings.initial_admin_password

    if not email or not username or not password:
        raise ValueError(
            "INITIAL_ADMIN_EMAIL, INITIAL_ADMIN_USERNAME, and INITIAL_ADMIN_PASSWORD must be set."
        )
    if len(password) < 8:
        raise ValueError("INITIAL_ADMIN_PASSWORD must be at least 8 characters.")

    existing_user = (
        db.query(UserModel)
        .filter((UserModel.email == email) | (UserModel.username == username))
        .first()
    )
    if existing_user:
        existing_user.role = "admin"
        existing_user.is_active = True
        db.commit()
        AuditService(db).record_event(
            event_type="user.admin.bootstrapped",
            resource_type="user",
            resource_id=existing_user.id,
            action="promote_initial_admin",
            outcome="success",
        )
        return True, f"Promoted existing user '{existing_user.username}' to admin."

    admin_user = UserModel(
        email=email,
        username=username,
        password_hash=hash_password(password),
        role="admin",
        is_active=True,
    )
    db.add(admin_user)
    db.commit()
    db.refresh(admin_user)

    AuditService(db).record_event(
        event_type="user.admin.bootstrapped",
        resource_type="user",
        resource_id=admin_user.id,
        action="create_initial_admin",
        outcome="success",
    )
    logger.info("Bootstrapped initial admin user_id=%s", admin_user.id)
    return True, f"Created initial admin '{admin_user.username}'."


def main() -> int:
    settings = get_settings()
    db = SessionLocal()
    try:
        created, msg = bootstrap_initial_admin(db, settings)
        print(msg)
        return 0 if created or "already exists" in msg else 1
    except Exception as exc:
        print(f"Bootstrap failed: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
