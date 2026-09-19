"""Unit tests for the Social / OAuth endpoints in /api/v1/auth."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
import respx
from httpx import ASGITransport, AsyncClient, Response

from enxame.api import main
from enxame.api.deps import get_session
from enxame.config import get_settings
from enxame.db.models import UserRow, WorkspaceMembershipRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG, WorkspaceRole
from enxame.security.auth import decode_access_token


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None


class InMemorySession:
    def __init__(self) -> None:
        self.users: dict[uuid.UUID, UserRow] = {}
        self.memberships: dict[uuid.UUID, WorkspaceMembershipRow] = {}
        self.workspaces: dict[uuid.UUID, WorkspaceRow] = {
            DEFAULT_WORKSPACE_ID: WorkspaceRow(
                id=DEFAULT_WORKSPACE_ID,
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default Workspace",
                status="active",
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
        }

    def add(self, entity: Any) -> None:
        if isinstance(entity, UserRow):
            self.users[entity.id] = entity
        elif isinstance(entity, WorkspaceMembershipRow):
            self.memberships[entity.id] = entity
        elif isinstance(entity, WorkspaceRow):
            self.workspaces[entity.id] = entity

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass

    async def get(self, entity_cls: type, ident: Any) -> Any | None:
        if entity_cls is UserRow:
            return self.users.get(ident)
        elif entity_cls is WorkspaceMembershipRow:
            return self.memberships.get(ident)
        elif entity_cls is WorkspaceRow:
            return self.workspaces.get(ident)
        return None

    async def execute(self, statement: Any) -> FakeResult:
        stmt_str = str(statement).lower()
        if "from users" in stmt_str:
            try:
                compiled = statement.compile()
                params = getattr(compiled, "params", {})
                target_email = next((v for k, v in params.items() if "email" in k.lower()), None)
                if target_email:
                    found = [u for u in self.users.values() if u.email == target_email]
                    return FakeResult(found)
            except (AttributeError, ValueError, KeyError):
                pass
            return FakeResult(list(self.users.values()))
        elif "from workspace_memberships" in stmt_str:
            return FakeResult(list(self.memberships.values()))
        elif "from workspaces" in stmt_str:
            return FakeResult(list(self.workspaces.values()))
        return FakeResult([])


@pytest.fixture
def fake_db() -> InMemorySession:
    return InMemorySession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_db: InMemorySession) -> Any:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-32-bytes-minimum-here!")
    monkeypatch.setenv("AUTH_DISABLED", "false")
    monkeypatch.setenv("AUTH_PROVIDER", "local")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "google-client-id-123.apps.googleusercontent.com")
    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh-client-id-abc")
    get_settings.cache_clear()

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_db
    return app


@pytest.fixture
async def client(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_get_auth_config(client: AsyncClient) -> None:
    res = await client.get("/api/v1/auth/config")
    assert res.status_code == 200
    data = res.json()
    assert data["provider"] == "local"
    assert data["auth_disabled"] is False
    assert data["google_enabled"] is True
    assert data["google_client_id"] == "google-client-id-123.apps.googleusercontent.com"
    assert data["github_enabled"] is True
    assert data["github_client_id"] == "gh-client-id-abc"


@pytest.mark.asyncio
async def test_social_login_jit_creates_user_and_membership(
    client: AsyncClient, fake_db: InMemorySession
) -> None:
    payload = {
        "provider": "google",
        "email": "social-user@google.com",
        "name": "Social User",
        "avatar_url": "https://google.com/photo.jpg",
    }
    response = await client.post("/api/v1/auth/social", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "social-user@google.com"
    assert data["user"]["name"] == "Social User"
    assert data["user"]["avatar_url"] == "https://google.com/photo.jpg"

    # Verify user was saved in database
    assert len(fake_db.users) == 1
    created_user = next(iter(fake_db.users.values()))
    assert created_user.email == "social-user@google.com"
    assert created_user.hashed_password is None

    # Verify membership was created for default workspace
    assert len(fake_db.memberships) == 1
    mem = next(iter(fake_db.memberships.values()))
    assert mem.user_id == created_user.id
    assert mem.workspace_id == DEFAULT_WORKSPACE_ID
    assert mem.role == WorkspaceRole.ADMIN


@pytest.mark.asyncio
@respx.mock
async def test_social_login_with_google_token_exchange(
    client: AsyncClient, fake_db: InMemorySession
) -> None:
    respx.get("https://www.googleapis.com/oauth2/v3/userinfo").mock(
        return_value=Response(
            200,
            json={
                "sub": "google-uid-111",
                "email": "federated@example.com",
                "email_verified": True,
                "name": "Federated User",
                "picture": "https://example.com/federated.png",
            },
        )
    )

    payload = {
        "provider": "google",
        "token": "valid-token",
    }
    response = await client.post("/api/v1/auth/social", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["user"]["email"] == "federated@example.com"
    assert data["user"]["name"] == "Federated User"

    # Token can be verified
    token_claims = decode_access_token(
        data["access_token"],
        secret="test-secret-key-32-bytes-minimum-here!",
    )
    assert token_claims.email == "federated@example.com"


@pytest.mark.asyncio
async def test_social_login_links_existing_user(
    client: AsyncClient, fake_db: InMemorySession
) -> None:
    existing_id = uuid.uuid4()
    existing_user = UserRow(
        id=existing_id,
        email="existing@example.com",
        name="Old Name",
        avatar_url=None,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    fake_db.users[existing_id] = existing_user

    payload = {
        "provider": "github",
        "email": "existing@example.com",
        "name": "Updated GitHub Name",
        "avatar_url": "https://github.com/avatar.jpg",
    }
    response = await client.post("/api/v1/auth/social", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["user"]["id"] == str(existing_id)
    assert data["user"]["name"] == "Updated GitHub Name"
    assert data["user"]["avatar_url"] == "https://github.com/avatar.jpg"
    assert len(fake_db.users) == 1
