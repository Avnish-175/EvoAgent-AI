"""Unit tests for password hashing, signed tokens, lockout, and AuthService."""

import pytest

from app.core.config import Settings
from app.core.security import (
    TokenValidationError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.services.auth_service import (
    AuthAccountLockedError,
    AuthConflictError,
    AuthError,
    AuthService,
)


def test_password_hashing_and_verification():
    hashed = hash_password("StrongPass123!")
    assert hashed.startswith("pbkdf2_sha256$")
    assert "StrongPass123!" not in hashed
    assert verify_password("StrongPass123!", hashed) is True
    assert verify_password("WrongPass", hashed) is False


def test_token_creation_validation_and_expiration():
    secret = "unit-test-secret-key-at-least-32-bytes"
    tok = create_access_token("u-1", "user", secret_key=secret, expires_minutes=30)
    payload = decode_access_token(tok["access_token"], secret_key=secret)
    assert payload["sub"] == "u-1"
    assert payload["role"] == "user"

    # Expired token
    expired = create_access_token("u-1", "user", secret_key=secret, expires_minutes=-1)
    with pytest.raises(TokenValidationError):
        decode_access_token(expired["access_token"], secret_key=secret)

    # Tampered signature
    with pytest.raises(TokenValidationError):
        decode_access_token(tok["access_token"] + "tamper", secret_key=secret)


def test_auth_service_register_login_lockout_disabled_and_revocation(db_session):
    settings = Settings(
        auth_secret_key="test-secret-key-long-enough",
        auth_max_failed_attempts=3,
        auth_lockout_minutes=15,
    )
    svc = AuthService(db_session, settings)

    user = svc.register_user("alice@example.com", "alice", "Password123!")
    assert user.role == "user"
    assert user.is_active is True

    with pytest.raises(AuthConflictError):
        svc.register_user("alice@example.com", "alice2", "Password123!")

    # Failed attempts trigger lockout
    for _ in range(3):
        with pytest.raises(AuthError):
            svc.authenticate_user("alice", "bad-password")

    with pytest.raises(AuthAccountLockedError):
        svc.authenticate_user("alice", "Password123!")

    # Unlock and verify login + logout revocation
    user.locked_until = None
    user.failed_login_attempts = 0
    db_session.commit()

    authed, tok = svc.authenticate_user("alice@example.com", "Password123!")
    assert authed.id == user.id
    validated = svc.validate_token(tok["access_token"])
    assert validated.id == user.id

    svc.revoke_token(tok["access_token"])
    with pytest.raises(AuthError):
        svc.validate_token(tok["access_token"])

    # Disabled user cannot authenticate
    svc.update_user_status(user.id, is_active=False)
    with pytest.raises(AuthAccountLockedError):
        svc.authenticate_user("alice", "Password123!")
