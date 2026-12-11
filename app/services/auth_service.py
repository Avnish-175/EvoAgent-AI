"""AuthService: registration, login with lockout protection, token revocation, and RBAC user management."""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.security import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db.models import RevokedTokenModel, UserModel
from app.services.audit_service import AuditService

logger = get_logger(__name__)

VALID_ROLES = {"user", "operator", "admin"}


class AuthError(Exception):
    """Authentication failure (401)."""


class AuthConflictError(Exception):
    """Duplicate email or username (409)."""


class AuthAccountLockedError(Exception):
    """Account temporarily locked or disabled (403)."""


class AuthNotFoundError(Exception):
    """User not found (404)."""


class AuthService:
    """Handles user lifecycle, password verification, token issuance/revocation, and RBAC."""

    def __init__(self, db: Session, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self._audit = AuditService(db)

    def register_user(self, email: str, username: str, password: str) -> UserModel:
        norm_email = email.strip().lower()
        norm_username = username.strip()

        existing = (
            self._db.query(UserModel)
            .filter(
                or_(
                    UserModel.email == norm_email,
                    UserModel.username == norm_username,
                )
            )
            .first()
        )
        if existing:
            raise AuthConflictError("Email or username is already registered.")

        user = UserModel(
            email=norm_email,
            username=norm_username,
            password_hash=hash_password(password),
            role="user",  # Never trust client-supplied roles on registration
            is_active=True,
        )
        self._db.add(user)
        self._db.commit()
        self._db.refresh(user)
        logger.info("Registered new user: user_id=%s username=%s", user.id, user.username)
        return user

    def authenticate_user(
        self, username_or_email: str, password: str
    ) -> Tuple[UserModel, Dict[str, Any]]:
        ident = username_or_email.strip()
        user = (
            self._db.query(UserModel)
            .filter(
                or_(
                    UserModel.email == ident.lower(),
                    UserModel.username == ident,
                )
            )
            .first()
        )
        if not user:
            logger.warning("Failed login attempt for unknown identifier.")
            raise AuthError("Invalid credentials.")

        if not user.is_active:
            logger.warning("Blocked login for disabled account: user_id=%s", user.id)
            raise AuthAccountLockedError("Account is disabled.")

        now = datetime.now(timezone.utc)
        if user.locked_until:
            locked_until = (
                user.locked_until
                if user.locked_until.tzinfo
                else user.locked_until.replace(tzinfo=timezone.utc)
            )
            if now < locked_until:
                logger.warning("Blocked login for locked account: user_id=%s", user.id)
                raise AuthAccountLockedError(
                    "Account temporarily locked due to repeated failed login attempts."
                )

        if not verify_password(password, user.password_hash):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= self._settings.auth_max_failed_attempts:
                user.locked_until = now + timedelta(
                    minutes=self._settings.auth_lockout_minutes
                )
                logger.warning(
                    "Account locked after %s failed attempts: user_id=%s",
                    user.failed_login_attempts,
                    user.id,
                )
            self._db.commit()
            self._audit.record_event(
                event_type="auth.login.failed",
                resource_type="user",
                resource_id=user.id,
                action="login",
                outcome="failure",
                actor_user_id=user.id,
                metadata={"locked": bool(user.locked_until)},
            )
            raise AuthError("Invalid credentials.")

        user.failed_login_attempts = 0
        user.locked_until = None
        self._db.commit()

        token_info = create_access_token(
            user_id=user.id,
            role=user.role,
            secret_key=self._settings.auth_secret_key,
            expires_minutes=self._settings.auth_token_expire_minutes,
        )
        logger.info("User authenticated: user_id=%s role=%s", user.id, user.role)
        return user, token_info

    def validate_token(self, token: str) -> UserModel:
        try:
            payload = decode_access_token(token, self._settings.auth_secret_key)
        except TokenValidationError as exc:
            raise AuthError(str(exc)) from exc

        jti = payload["jti"]
        revoked = (
            self._db.query(RevokedTokenModel)
            .filter(RevokedTokenModel.jti == jti)
            .first()
        )
        if revoked:
            raise AuthError("Token has been revoked.")

        user = (
            self._db.query(UserModel)
            .filter(UserModel.id == payload["sub"])
            .first()
        )
        if not user or not user.is_active:
            raise AuthError("User account is inactive or missing.")

        return user

    def revoke_token(self, token: str) -> None:
        try:
            payload = decode_access_token(token, self._settings.auth_secret_key)
        except TokenValidationError:
            return

        jti = payload["jti"]
        existing = (
            self._db.query(RevokedTokenModel)
            .filter(RevokedTokenModel.jti == jti)
            .first()
        )
        if existing:
            return

        exp_dt = datetime.fromtimestamp(float(payload["exp"]), tz=timezone.utc)
        self._db.add(
            RevokedTokenModel(
                jti=jti,
                user_id=payload["sub"],
                expires_at=exp_dt,
            )
        )
        self._db.commit()
        logger.info("Revoked access token for user_id=%s", payload["sub"])

    def change_password(
        self, user: UserModel, current_password: str, new_password: str
    ) -> None:
        if not verify_password(current_password, user.password_hash):
            raise AuthError("Current password is incorrect.")
        user.password_hash = hash_password(new_password)
        self._db.commit()
        logger.info("Password changed for user_id=%s", user.id)

    def list_users(self, limit: int = 50, offset: int = 0) -> List[UserModel]:
        return (
            self._db.query(UserModel)
            .order_by(desc(UserModel.created_at))
            .offset(offset)
            .limit(limit)
            .all()
        )

    def update_user_status(self, user_id: str, is_active: bool) -> UserModel:
        user = self._db.query(UserModel).filter(UserModel.id == user_id).first()
        if not user:
            raise AuthNotFoundError(f"User '{user_id}' not found.")
        user.is_active = is_active
        self._db.commit()
        self._db.refresh(user)
        self._audit.record_event(
            event_type="user.status.updated",
            resource_type="user",
            resource_id=user.id,
            action="update_status",
            outcome="success",
            metadata={"is_active": is_active},
        )
        logger.info("Updated user active status: user_id=%s is_active=%s", user.id, is_active)
        return user

    def update_user_role(self, user_id: str, role: str) -> UserModel:
        if role not in VALID_ROLES:
            raise ValueError(f"Invalid role '{role}'.")
        user = self._db.query(UserModel).filter(UserModel.id == user_id).first()
        if not user:
            raise AuthNotFoundError(f"User '{user_id}' not found.")
        user.role = role
        self._db.commit()
        self._db.refresh(user)
        self._audit.record_event(
            event_type="user.role.updated",
            resource_type="user",
            resource_id=user.id,
            action="update_role",
            outcome="success",
            metadata={"new_role": role},
        )
        logger.info("Updated user role: user_id=%s role=%s", user.id, role)
        return user
