"""Authentication security module for enxame.

Provides password hashing (bcrypt), JWT access token generation, and agnostic JWT validation
supporting local shared secrets (`JWT_SECRET`) and Supabase-compatible tokens (`SUPABASE_JWT_SECRET`).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt

DEFAULT_JWT_ALGORITHM = "HS256"
DEFAULT_JWT_EXPIRATION_MINUTES = 60 * 24 * 7  # 7 days
_FALLBACK_DEV_JWT_SECRET = "enxame-dev-insecure-jwt-secret-key-32-chars-long"


class AuthSecurityError(Exception):
    """Base exception for authentication security operations."""


class TokenExpiredError(AuthSecurityError):
    """Raised when an access token has expired."""


class InvalidTokenError(AuthSecurityError):
    """Raised when an access token cannot be validated or is malformed."""


@dataclass(frozen=True)
class TokenPayload:
    """Decoded token payload containing standard user identity claims."""

    user_id: uuid.UUID
    email: str
    sub: str
    raw_claims: dict[str, Any] = field(default_factory=dict)


def hash_password(password: str) -> str:
    """Hash a plaintext password with bcrypt."""
    pw_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(pw_bytes, salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hashed password."""
    if not plain_password or not hashed_password:
        return False
    try:
        pw_bytes = plain_password.encode("utf-8")
        hash_bytes = hashed_password.encode("utf-8")
        return bcrypt.checkpw(pw_bytes, hash_bytes)
    except (ValueError, TypeError):
        return False


def _get_primary_secret(secret: str | None = None) -> str:
    if secret:
        return secret
    env_secret = os.environ.get("JWT_SECRET")
    if env_secret:
        return env_secret
    return _FALLBACK_DEV_JWT_SECRET


def create_access_token(
    user_id: uuid.UUID | str,
    email: str,
    extra_claims: dict[str, Any] | None = None,
    expires_delta: timedelta | None = None,
    secret: str | None = None,
    algorithm: str = DEFAULT_JWT_ALGORITHM,
) -> str:
    """Generate a signed JWT access token for a user with standard claims."""
    now = datetime.now(UTC)
    if expires_delta is not None:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=DEFAULT_JWT_EXPIRATION_MINUTES)

    sub_str = str(user_id)
    payload: dict[str, Any] = {
        "sub": sub_str,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)

    signing_secret = _get_primary_secret(secret)
    encoded = jwt.encode(payload, signing_secret, algorithm=algorithm)
    return encoded


def decode_access_token(
    token: str,
    secret: str | None = None,
    fallback_secrets: list[str] | None = None,
    algorithms: list[str] | None = None,
) -> TokenPayload:
    """Decode and validate a JWT access token.

    Attempts validation with the primary secret, falling back to any provided fallback
    secrets (such as `SUPABASE_JWT_SECRET`) if signature verification fails.
    """
    if algorithms is None:
        algorithms = [DEFAULT_JWT_ALGORITHM]

    secrets_to_try: list[str] = []
    primary = _get_primary_secret(secret)
    secrets_to_try.append(primary)

    if fallback_secrets:
        for s in fallback_secrets:
            if s and s not in secrets_to_try:
                secrets_to_try.append(s)

    # If SUPABASE_JWT_SECRET is in environment and not already tried, add it
    env_supabase = os.environ.get("SUPABASE_JWT_SECRET")
    if env_supabase and env_supabase not in secrets_to_try:
        secrets_to_try.append(env_supabase)

    last_exc: Exception | None = None

    for candidate_secret in secrets_to_try:
        try:
            payload = jwt.decode(token, candidate_secret, algorithms=algorithms)
            sub = payload.get("sub")
            email = payload.get("email", "")
            if not sub:
                raise InvalidTokenError("Token missing 'sub' claim")
            try:
                user_id = uuid.UUID(str(sub))
            except ValueError as val_err:
                raise InvalidTokenError(f"Invalid UUID in 'sub' claim: {sub}") from val_err

            return TokenPayload(
                user_id=user_id,
                email=email,
                sub=str(sub),
                raw_claims=payload,
            )
        except jwt.ExpiredSignatureError as exp_err:
            raise TokenExpiredError("Access token has expired") from exp_err
        except jwt.InvalidSignatureError as sig_err:
            last_exc = sig_err
            continue
        except jwt.PyJWTError as jwt_err:
            raise InvalidTokenError(f"Invalid access token: {jwt_err}") from jwt_err
        except Exception as exc:
            raise InvalidTokenError(f"Token decoding failed: {exc}") from exc

    if isinstance(last_exc, jwt.InvalidSignatureError):
        raise InvalidTokenError("Invalid token signature") from last_exc

    raise InvalidTokenError("Failed to decode token")
