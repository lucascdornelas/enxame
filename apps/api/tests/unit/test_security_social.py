"""Unit tests for social and federated authentication service."""

from __future__ import annotations

import pytest
import respx
from httpx import Response

from enxame.security.auth import create_access_token
from enxame.security.social import (
    exchange_github_code,
    exchange_google_code,
    fetch_github_user_profile,
    fetch_google_user_profile,
    resolve_social_profile,
    verify_supabase_token,
)


@pytest.mark.asyncio
async def test_resolve_profile_with_direct_data() -> None:
    profile = await resolve_social_profile(
        provider="google",
        email="direct@example.com",
        name="Direct User",
        avatar_url="https://example.com/avatar.png",
    )
    assert profile.email == "direct@example.com"
    assert profile.name == "Direct User"
    assert profile.avatar_url == "https://example.com/avatar.png"
    assert profile.provider == "google"


@pytest.mark.asyncio
@respx.mock
async def test_google_token_profile_fetch() -> None:
    respx.get("https://www.googleapis.com/oauth2/v3/userinfo").mock(
        return_value=Response(
            200,
            json={
                "sub": "google-123456",
                "email": "ada@lovelace.org",
                "email_verified": True,
                "name": "Ada Lovelace",
                "picture": "https://lh3.googleusercontent.com/a/ada.jpg",
            },
        )
    )

    profile = await fetch_google_user_profile(token="valid-google-access-token")
    assert profile.email == "ada@lovelace.org"
    assert profile.name == "Ada Lovelace"
    assert profile.avatar_url == "https://lh3.googleusercontent.com/a/ada.jpg"
    assert profile.provider == "google"
    assert profile.provider_user_id == "google-123456"


@pytest.mark.asyncio
@respx.mock
async def test_google_code_exchange() -> None:
    respx.post("https://oauth2.googleapis.com/token").mock(
        return_value=Response(
            200,
            json={
                "access_token": "mocked-google-access-token",
                "token_type": "Bearer",
                "expires_in": 3600,
            },
        )
    )
    respx.get("https://www.googleapis.com/oauth2/v3/userinfo").mock(
        return_value=Response(
            200,
            json={
                "sub": "google-789",
                "email": "grace@hopper.org",
                "email_verified": True,
                "name": "Grace Hopper",
                "picture": "https://example.com/grace.jpg",
            },
        )
    )

    access_token = await exchange_google_code(
        code="auth-code-123",
        redirect_uri="http://localhost:3000/login",
        client_id="google-client-id",
        client_secret="google-client-secret",
    )
    assert access_token == "mocked-google-access-token"

    profile = await fetch_google_user_profile(token=access_token)
    assert profile.email == "grace@hopper.org"
    assert profile.name == "Grace Hopper"


@pytest.mark.asyncio
@respx.mock
async def test_github_code_exchange_and_profile_fetch() -> None:
    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=Response(
            200,
            json={
                "access_token": "mocked-gh-token",
                "token_type": "bearer",
            },
        )
    )
    respx.get("https://api.github.com/user").mock(
        return_value=Response(
            200,
            json={
                "id": 999123,
                "login": "octocat",
                "name": "The Octocat",
                "avatar_url": "https://github.com/images/octocat.png",
                "email": None,
            },
        )
    )
    respx.get("https://api.github.com/user/emails").mock(
        return_value=Response(
            200,
            json=[
                {"email": "unverified@github.com", "primary": False, "verified": False},
                {"email": "octocat@github.com", "primary": True, "verified": True},
            ],
        )
    )

    token = await exchange_github_code(
        code="gh-code-abc",
        client_id="gh-client-id",
        client_secret="gh-client-secret",
    )
    assert token == "mocked-gh-token"

    profile = await fetch_github_user_profile(token=token)
    assert profile.email == "octocat@github.com"
    assert profile.name == "The Octocat"
    assert profile.avatar_url == "https://github.com/images/octocat.png"
    assert profile.provider == "github"
    assert profile.provider_user_id == "999123"


def test_supabase_token_verification() -> None:
    supabase_secret = "supabase-super-secret-jwt-key-32-chars-long!"
    import uuid

    user_id = uuid.uuid4()
    extra_claims = {
        "user_metadata": {
            "full_name": "Supabase User",
            "avatar_url": "https://supabase.com/avatar.png",
        }
    }
    jwt_token = create_access_token(
        user_id=user_id,
        email="supabase@example.com",
        extra_claims=extra_claims,
        secret=supabase_secret,
    )

    profile = verify_supabase_token(token=jwt_token, supabase_jwt_secret=supabase_secret)
    assert profile.email == "supabase@example.com"
    assert profile.name == "Supabase User"
    assert profile.avatar_url == "https://supabase.com/avatar.png"
    assert profile.provider == "supabase"
    assert profile.provider_user_id == str(user_id)
