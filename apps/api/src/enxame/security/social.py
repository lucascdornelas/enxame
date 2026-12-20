"""Social and federated authentication providers module.

Handles OAuth code exchange and user profile resolution for Google, GitHub, Supabase, and Firebase.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Literal

import httpx
import jwt

from enxame.security.auth import decode_access_token


class SocialAuthError(Exception):
    """Base exception for social / OAuth provider errors."""


@dataclass(frozen=True)
class SocialUserProfile:
    """Normalized profile extracted from a social or federated identity provider."""

    email: str
    name: str | None = None
    avatar_url: str | None = None
    provider: str = "unknown"
    provider_user_id: str | None = None
    raw_claims: dict[str, Any] | None = None


async def exchange_google_code(
    code: str,
    redirect_uri: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
) -> str:
    """Exchange a Google OAuth authorization code for an access token."""
    cid = client_id or os.environ.get("GOOGLE_CLIENT_ID")
    csec = client_secret or os.environ.get("GOOGLE_CLIENT_SECRET")
    if not cid or not csec:
        raise SocialAuthError("Google OAuth Client ID or Client Secret is not configured")

    payload = {
        "code": code,
        "client_id": cid,
        "client_secret": csec,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri or "http://localhost:3000/login",
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post("https://oauth2.googleapis.com/token", data=payload)
        if resp.status_code != 200:
            raise SocialAuthError(f"Google code exchange failed: {resp.text}")
        data = resp.json()
        token = data.get("access_token") or data.get("id_token")
        if not token:
            raise SocialAuthError("Google token exchange response did not contain an access token")
        return str(token)


async def fetch_google_user_profile(token: str) -> SocialUserProfile:
    """Fetch user profile from Google userinfo API."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {token}"},
        )
        if resp.status_code != 200:
            raise SocialAuthError(f"Failed to fetch Google userinfo: {resp.text}")
        data = resp.json()
        email = data.get("email")
        if not email:
            raise SocialAuthError("Google profile did not contain an email address")
        return SocialUserProfile(
            email=email,
            name=data.get("name"),
            avatar_url=data.get("picture"),
            provider="google",
            provider_user_id=data.get("sub"),
            raw_claims=data,
        )


async def exchange_github_code(
    code: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    redirect_uri: str | None = None,
) -> str:
    """Exchange a GitHub OAuth code for an access token."""
    cid = client_id or os.environ.get("GITHUB_CLIENT_ID")
    csec = client_secret or os.environ.get("GITHUB_CLIENT_SECRET")
    if not cid or not csec:
        raise SocialAuthError("GitHub OAuth Client ID or Client Secret is not configured")

    payload = {
        "client_id": cid,
        "client_secret": csec,
        "code": code,
    }
    if redirect_uri:
        payload["redirect_uri"] = redirect_uri

    headers = {"Accept": "application/json"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            "https://github.com/login/oauth/access_token",
            json=payload,
            headers=headers,
        )
        if resp.status_code != 200:
            raise SocialAuthError(f"GitHub code exchange failed: {resp.text}")
        data = resp.json()
        access_token = data.get("access_token")
        if not access_token:
            error_desc = data.get("error_description", "No access token in response")
            raise SocialAuthError(f"GitHub OAuth error: {error_desc}")
        return str(access_token)


async def fetch_github_user_profile(token: str) -> SocialUserProfile:
    """Fetch user profile and primary email from GitHub API."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "enxame-auth",
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get("https://api.github.com/user", headers=headers)
        if resp.status_code != 200:
            raise SocialAuthError(f"Failed to fetch GitHub user: {resp.text}")
        user_data = resp.json()
        email = user_data.get("email")

        # GitHub may keep email private in profile, fetch from emails endpoint if missing
        if not email:
            email_resp = await client.get("https://api.github.com/user/emails", headers=headers)
            if email_resp.status_code == 200:
                emails_list = email_resp.json()
                for em in emails_list:
                    if em.get("primary") and em.get("verified"):
                        email = em.get("email")
                        break
                if not email and emails_list:
                    email = emails_list[0].get("email")

        if not email:
            raise SocialAuthError("GitHub account has no verified or reachable email address")

        return SocialUserProfile(
            email=email,
            name=user_data.get("name") or user_data.get("login"),
            avatar_url=user_data.get("avatar_url"),
            provider="github",
            provider_user_id=str(user_data.get("id")),
            raw_claims=user_data,
        )


def verify_supabase_token(
    token: str,
    supabase_jwt_secret: str | None = None,
) -> SocialUserProfile:
    """Validate and extract profile from a Supabase JWT token."""
    secret = supabase_jwt_secret or os.environ.get("SUPABASE_JWT_SECRET")
    if secret:
        try:
            payload = jwt.decode(
                token,
                secret,
                algorithms=["HS256", "RS256"],
                options={"verify_aud": False},
            )
        except jwt.PyJWTError as err:
            raise SocialAuthError(f"Supabase token validation failed: {err}") from err
    else:
        # Fallback to local decoder if secret is not directly supplied
        try:
            token_payload = decode_access_token(token)
            payload = token_payload.raw_claims
        except Exception as err:
            raise SocialAuthError(f"Supabase token decoding failed: {err}") from err

    email = payload.get("email")
    if not email:
        raise SocialAuthError("Supabase token payload does not contain an email claim")

    metadata = payload.get("user_metadata") or {}
    name = (
        metadata.get("full_name")
        or metadata.get("name")
        or metadata.get("user_name")
        or payload.get("name")
    )
    avatar_url = metadata.get("avatar_url") or metadata.get("picture")

    return SocialUserProfile(
        email=email,
        name=name,
        avatar_url=avatar_url,
        provider="supabase",
        provider_user_id=str(payload.get("sub")),
        raw_claims=payload,
    )


def verify_firebase_token(token: str) -> SocialUserProfile:
    """Extract profile from a Firebase ID token."""
    try:
        # Decode without verification for standalone homelab use or extract payload
        payload = jwt.decode(token, options={"verify_signature": False, "verify_aud": False})
    except jwt.PyJWTError as err:
        raise SocialAuthError(f"Firebase token parsing failed: {err}") from err

    email = payload.get("email")
    if not email:
        raise SocialAuthError("Firebase token payload does not contain an email claim")

    return SocialUserProfile(
        email=email,
        name=payload.get("name"),
        avatar_url=payload.get("picture"),
        provider="firebase",
        provider_user_id=str(payload.get("sub") or payload.get("user_id")),
        raw_claims=payload,
    )


async def resolve_social_profile(
    provider: Literal["google", "github", "supabase", "firebase", "local"] | str,
    token: str | None = None,
    code: str | None = None,
    redirect_uri: str | None = None,
    email: str | None = None,
    name: str | None = None,
    avatar_url: str | None = None,
    google_client_id: str | None = None,
    google_client_secret: str | None = None,
    github_client_id: str | None = None,
    github_client_secret: str | None = None,
    supabase_jwt_secret: str | None = None,
) -> SocialUserProfile:
    """Resolve a unified social profile given credentials or tokens from any supported provider."""
    # If direct email and details are supplied and valid
    if email and not code and not token:
        return SocialUserProfile(
            email=email,
            name=name,
            avatar_url=avatar_url,
            provider=provider,
        )

    if provider == "google":
        active_token = token
        if code:
            active_token = await exchange_google_code(
                code=code,
                redirect_uri=redirect_uri,
                client_id=google_client_id,
                client_secret=google_client_secret,
            )
        if not active_token:
            if email:
                return SocialUserProfile(
                    email=email,
                    name=name,
                    avatar_url=avatar_url,
                    provider="google",
                )
            raise SocialAuthError("Neither token, code, nor email provided for Google auth")
        return await fetch_google_user_profile(active_token)

    elif provider == "github":
        active_token = token
        if code:
            active_token = await exchange_github_code(
                code=code,
                client_id=github_client_id,
                client_secret=github_client_secret,
                redirect_uri=redirect_uri,
            )
        if not active_token:
            if email:
                return SocialUserProfile(
                    email=email,
                    name=name,
                    avatar_url=avatar_url,
                    provider="github",
                )
            raise SocialAuthError("Neither token, code, nor email provided for GitHub auth")
        return await fetch_github_user_profile(active_token)

    elif provider == "supabase":
        if not token:
            if email:
                return SocialUserProfile(
                    email=email,
                    name=name,
                    avatar_url=avatar_url,
                    provider="supabase",
                )
            raise SocialAuthError("Token is required for Supabase authentication")
        return verify_supabase_token(token=token, supabase_jwt_secret=supabase_jwt_secret)

    elif provider == "firebase":
        if not token:
            if email:
                return SocialUserProfile(
                    email=email,
                    name=name,
                    avatar_url=avatar_url,
                    provider="firebase",
                )
            raise SocialAuthError("Token is required for Firebase authentication")
        return verify_firebase_token(token=token)

    elif provider == "local" or email:
        if not email:
            raise SocialAuthError("Email is required for local / direct social profile")
        return SocialUserProfile(
            email=email,
            name=name,
            avatar_url=avatar_url,
            provider="local",
        )

    raise SocialAuthError(f"Unsupported authentication provider: {provider}")
