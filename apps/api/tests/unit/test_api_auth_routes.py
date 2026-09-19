"""Unit tests for the Auth REST API routes (/api/v1/auth).

Tests:
- POST /api/v1/auth/register (successful registration, conflict on duplicate email)
- POST /api/v1/auth/login (successful login, rejection on bad password or unknown user)
- GET /api/v1/auth/me (returns user and membership details when authenticated)
- Fallback behaviour when AUTH_DISABLED=true.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.config import get_settings
from enxame.db.models import UserRow, WorkspaceMembershipRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG, WorkspaceRole
from enxame.security.auth import hash_password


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
    get_settings.cache_clear()

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_db
    return app


@pytest.fixture
async def client(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_register_creates_user_and_returns_token(
    client: AsyncClient, fake_db: InMemorySession
) -> None:
    payload = {
        "email": "newuser@enxame.ai",
        "password": "StrongPassword123!",
        "name": "New User",
    }
    response = await client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "newuser@enxame.ai"
    assert data["user"]["name"] == "New User"
    assert len(fake_db.users) == 1


@pytest.mark.asyncio
async def test_register_duplicate_email_returns_409(
    client: AsyncClient, fake_db: InMemorySession
) -> None:
    existing_user = UserRow(
        id=uuid.uuid4(),
        email="existing@enxame.ai",
        hashed_password=hash_password("Password123!"),
        name="Existing",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    fake_db.users[existing_user.id] = existing_user

    payload = {
        "email": "existing@enxame.ai",
        "password": "AnotherPassword456!",
        "name": "Another",
    }
    response = await client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 409
    assert response.json()["code"] == "email_in_use"


@pytest.mark.asyncio
async def test_login_success_and_failure(
    client: AsyncClient, fake_db: InMemorySession
) -> None:
    user_id = uuid.uuid4()
    user = UserRow(
        id=user_id,
        email="login@enxame.ai",
        hashed_password=hash_password("Secret123!"),
        name="Login User",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    fake_db.users[user_id] = user

    # Wrong password
    bad_res = await client.post(
        "/api/v1/auth/login",
        json={"email": "login@enxame.ai", "password": "WrongPassword!"},
    )
    assert bad_res.status_code == 401
    assert bad_res.json()["code"] == "invalid_credentials"

    # Correct password
    ok_res = await client.post(
        "/api/v1/auth/login",
        json={"email": "login@enxame.ai", "password": "Secret123!"},
    )
    assert ok_res.status_code == 200
    data = ok_res.json()
    assert "access_token" in data
    assert data["user"]["email"] == "login@enxame.ai"


@pytest.mark.asyncio
async def test_get_me_flow(
    client: AsyncClient, fake_db: InMemorySession
) -> None:
    # 1. Register
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "me@enxame.ai", "password": "MyPassword123!"},
    )
    token = reg.json()["access_token"]

    # 2. Get me with token
    res = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.json()
    assert data["email"] == "me@enxame.ai"
    assert data["active_role"] == WorkspaceRole.ADMIN


@pytest.mark.asyncio
async def test_get_me_fallback_when_auth_disabled(
    monkeypatch: pytest.MonkeyPatch, fake_db: InMemorySession
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    get_settings.cache_clear()

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as cl:
        res = await cl.get("/api/v1/auth/me")
        assert res.status_code == 200
        data = res.json()
        assert data["email"] == "admin@enxame.local"
        assert data["active_role"] == WorkspaceRole.ADMIN
