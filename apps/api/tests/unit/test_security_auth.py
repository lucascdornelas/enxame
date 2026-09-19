"""Unit tests for the authentication security module (enxame.security.auth).

Covers password hashing, password verification, JWT access token generation,
claims extraction (sub, email), expiration handling, and multi-secret validation (Supabase-compatible).
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from enxame.security.auth import (
    InvalidTokenError,
    TokenExpiredError,
    TokenPayload,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_hash_password_and_verify_success() -> None:
    raw = "MySecretPassword123!"
    hashed = hash_password(raw)

    assert hashed != raw
    assert hashed.startswith(("$2b$", "$2a$"))
    assert verify_password(raw, hashed) is True


def test_verify_password_failure() -> None:
    raw = "MySecretPassword123!"
    hashed = hash_password(raw)

    assert verify_password("WrongPassword456!", hashed) is False
    assert verify_password("", hashed) is False


def test_create_and_decode_access_token() -> None:
    user_id = uuid.uuid4()
    email = "operator@enxame.ai"
    secret = "test-secret-key-32-bytes-minimum-here!"

    token = create_access_token(
        user_id=user_id,
        email=email,
        secret=secret,
        expires_delta=timedelta(hours=1),
    )

    payload = decode_access_token(token, secret=secret)
    assert isinstance(payload, TokenPayload)
    assert payload.user_id == user_id
    assert payload.email == email
    assert payload.sub == str(user_id)


def test_decode_token_with_extra_claims() -> None:
    user_id = uuid.uuid4()
    email = "builder@enxame.ai"
    secret = "secret-1234567890-32-bytes-length-key!"

    token = create_access_token(
        user_id=user_id,
        email=email,
        secret=secret,
        extra_claims={"role": "admin", "custom_prop": "enxame"},
    )

    payload = decode_access_token(token, secret=secret)
    assert payload.raw_claims.get("role") == "admin"
    assert payload.raw_claims.get("custom_prop") == "enxame"


def test_decode_expired_token_raises_token_expired_error() -> None:
    user_id = uuid.uuid4()
    email = "expired@enxame.ai"
    secret = "secret-1234567890-32-bytes-length-key!"

    token = create_access_token(
        user_id=user_id,
        email=email,
        secret=secret,
        expires_delta=timedelta(seconds=-10),
    )

    with pytest.raises(TokenExpiredError):
        decode_access_token(token, secret=secret)


def test_decode_invalid_signature_raises_invalid_token_error() -> None:
    user_id = uuid.uuid4()
    email = "user@enxame.ai"
    secret_a = "secret-A-1234567890-32-bytes-key!!"
    secret_b = "secret-B-1234567890-32-bytes-key!!"
    token = create_access_token(user_id=user_id, email=email, secret=secret_a)

    with pytest.raises(InvalidTokenError):
        decode_access_token(token, secret=secret_b)


def test_decode_with_supabase_fallback_secret() -> None:
    user_id = uuid.uuid4()
    email = "supabase_user@enxame.ai"
    supabase_secret = "supabase-legacy-or-cloud-secret-32b!!"
    local_secret = "local-primary-secret-32-bytes-length!"

    # Token signed with Supabase secret
    token = create_access_token(user_id=user_id, email=email, secret=supabase_secret)

    # Decode passing local_secret as primary, but supabase_secret as fallback
    payload = decode_access_token(token, secret=local_secret, fallback_secrets=[supabase_secret])
    assert payload.user_id == user_id
    assert payload.email == email


def test_decode_malformed_token_raises_invalid_token_error() -> None:
    with pytest.raises(InvalidTokenError):
        decode_access_token("not.a.valid.jwt.token", secret="secret-32-bytes-length-minimum-key!")
