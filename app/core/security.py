"""Password hashing (PBKDF2-HMAC-SHA256) and signed access token utilities."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import secrets
from typing import Any, Dict
import uuid

_PBKDF2_ITERATIONS = 600_000
_PBKDF2_PREFIX = "pbkdf2_sha256"


class TokenValidationError(Exception):
    """Raised when an access token is malformed, expired, or has an invalid signature."""


def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        _PBKDF2_ITERATIONS,
    )
    return f"{_PBKDF2_PREFIX}${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        prefix, iter_str, salt_hex, digest_hex = stored_hash.split("$", 3)
        if prefix != _PBKDF2_PREFIX:
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except Exception:
        return False

    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(candidate, expected)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_access_token(
    user_id: str,
    role: str,
    secret_key: str,
    expires_minutes: int = 60,
) -> Dict[str, Any]:
    """Create a signed HS256 access token and return token metadata."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=expires_minutes)
    jti = str(uuid.uuid4())

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "role": role,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    token = f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"

    return {
        "access_token": token,
        "jti": jti,
        "expires_at": exp,
        "expires_in": expires_minutes * 60,
    }


def decode_access_token(token: str, secret_key: str) -> Dict[str, Any]:
    """Verify signature and expiration of an HS256 access token."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise TokenValidationError("Malformed token.")
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(
            secret_key.encode("utf-8"), signing_input, hashlib.sha256
        ).digest()
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise TokenValidationError("Invalid token signature.")

        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except TokenValidationError:
        raise
    except Exception as exc:
        raise TokenValidationError("Unable to decode token.") from exc

    exp = payload.get("exp")
    if not isinstance(exp, (int, float)):
        raise TokenValidationError("Token missing expiration.")
    if datetime.now(timezone.utc).timestamp() > float(exp):
        raise TokenValidationError("Token has expired.")

    if not payload.get("sub") or not payload.get("jti"):
        raise TokenValidationError("Token missing required claims.")

    return payload
