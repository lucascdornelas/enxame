"""Unit tests for Workspace Members REST API routes (/api/v1/workspaces/{workspace_id}/members).

Tests:
- GET /: list active members with user details and roles
- POST /invite: invite user by email with initial role (creates/links user and membership)
- POST /invite: 409 conflict when user is already a member
- POST /invite: 422 on invalid email
- PATCH /{member_id}: update role (admin only)
- PATCH /{member_id}: prevent demoting the last administrator (400)
- DELETE /{member_id}: revoke access (admin only)
- DELETE /{member_id}: prevent deleting the last administrator (400)
- RBAC role enforcement across all endpoints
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
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    WorkspaceRole,
)
from enxame.security.auth import create_access_token

NOW = datetime(2026, 9, 19, 12, 0, 0, tzinfo=UTC)


class FakeScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar(self) -> Any:
        return self._value

    def scalar_one(self) -> Any:
        return self._value


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def scalar(self) -> Any:
        return self._rows[0] if self._rows else None


class InMemoryMembersDb:
    def __init__(self) -> None:
        self.users: dict[uuid.UUID, UserRow] = {}
        self.memberships: dict[uuid.UUID, WorkspaceMembershipRow] = {}
        self.workspaces: dict[uuid.UUID, WorkspaceRow] = {
            DEFAULT_WORKSPACE_ID: WorkspaceRow(
                id=DEFAULT_WORKSPACE_ID,
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default Workspace",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            )
        }

    def add(self, entity: Any) -> None:
        if isinstance(entity, UserRow):
            self.users[entity.id] = entity
        elif isinstance(entity, WorkspaceMembershipRow):
            self.memberships[entity.id] = entity
        elif isinstance(entity, WorkspaceRow):
            self.workspaces[entity.id] = entity

    async def delete(self, entity: Any) -> None:
        if isinstance(entity, WorkspaceMembershipRow) and entity.id in self.memberships:
            del self.memberships[entity.id]
        elif isinstance(entity, UserRow) and entity.id in self.users:
            del self.users[entity.id]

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

    async def execute(self, statement: Any) -> Any:
        stmt_str = str(statement).lower()

        # Count admins
        if "count" in stmt_str and "workspace_memberships" in stmt_str:
            admins = [m for m in self.memberships.values() if m.role == WorkspaceRole.ADMIN.value]
            return FakeScalarResult(len(admins))

        # Join between WorkspaceMembershipRow and UserRow
        if "workspace_memberships" in stmt_str and "users" in stmt_str:
            target_wid = None
            target_mid = None
            try:
                compiled = statement.compile()
                params = getattr(compiled, "params", {})
                for k, v in params.items():
                    k_low = k.lower()
                    if v in self.workspaces or "workspace_id" in k_low:
                        target_wid = v
                    elif v in self.memberships:
                        target_mid = v
            except (AttributeError, ValueError, KeyError):
                pass

            rows = []
            for m in self.memberships.values():
                if target_wid and m.workspace_id != target_wid:
                    continue
                if target_mid and m.id != target_mid:
                    continue
                user = self.users.get(m.user_id)
                if user:
                    rows.append((m, user))
            return FakeResult(rows)

        # Single table users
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

        # Single table workspace_memberships
        if "from workspace_memberships" in stmt_str:
            try:
                compiled = statement.compile()
                params = getattr(compiled, "params", {})
                target_uid = next((v for k, v in params.items() if "user_id" in k.lower()), None)
                target_wid = next(
                    (v for k, v in params.items() if "workspace_id" in k.lower()), None
                )
                res = list(self.memberships.values())
                if target_uid:
                    res = [m for m in res if m.user_id == target_uid]
                if target_wid:
                    res = [m for m in res if m.workspace_id == target_wid]
                return FakeResult(res)
            except (AttributeError, ValueError, KeyError):
                pass
            return FakeResult(list(self.memberships.values()))

        if "from workspaces" in stmt_str:
            return FakeResult(list(self.workspaces.values()))

        return FakeResult([])


@pytest.fixture
def fake_db() -> InMemoryMembersDb:
    return InMemoryMembersDb()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_db: InMemoryMembersDb) -> Any:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("JWT_SECRET", "test-secret-key-32-bytes-minimum-here!")
    monkeypatch.setenv("AUTH_DISABLED", "false")
    get_settings.cache_clear()

    test_app = main.create_app()
    test_app.dependency_overrides[get_session] = lambda: fake_db
    return test_app


@pytest.fixture
async def client(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def seed_user_and_membership(
    db: InMemoryMembersDb,
    role: WorkspaceRole,
    email: str | None = None,
    name: str | None = None,
) -> tuple[UserRow, WorkspaceMembershipRow]:
    uid = uuid.uuid4()
    mid = uuid.uuid4()
    actual_email = email or f"{role.value}@example.com"
    actual_name = name or f"User {role.value.capitalize()}"

    user = UserRow(
        id=uid,
        email=actual_email,
        name=actual_name,
        avatar_url=None,
        created_at=NOW,
        updated_at=NOW,
    )
    membership = WorkspaceMembershipRow(
        id=mid,
        user_id=uid,
        workspace_id=DEFAULT_WORKSPACE_ID,
        role=role.value,
        created_at=NOW,
        updated_at=NOW,
    )
    db.add(user)
    db.add(membership)
    return user, membership


def auth_header_for(user: UserRow) -> dict[str, str]:
    token = create_access_token(
        user_id=user.id,
        email=user.email,
        secret="test-secret-key-32-bytes-minimum-here!",
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_list_members_empty_with_auth_disabled(
    monkeypatch: pytest.MonkeyPatch, fake_db: InMemoryMembersDb
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("AUTH_DISABLED", "true")
    get_settings.cache_clear()
    test_app = main.create_app()
    test_app.dependency_overrides[get_session] = lambda: fake_db

    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as c:
        resp = await c.get(f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["email"] == "admin@enxame.local"
        assert data[0]["role"] == "admin"


@pytest.mark.asyncio
async def test_list_members_authenticated(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)
    seed_user_and_membership(
        fake_db, WorkspaceRole.VIEWER, email="viewer@corp.com", name="Viewer User"
    )

    headers = auth_header_for(admin_user)
    resp = await client.get(f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    emails = {m["email"] for m in data}
    assert "admin@example.com" in emails
    assert "viewer@corp.com" in emails


@pytest.mark.asyncio
async def test_viewer_can_list_members(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    viewer_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.VIEWER)

    headers = auth_header_for(viewer_user)
    resp = await client.get(f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members", headers=headers)
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_invite_member_creates_user_and_membership(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)

    headers = auth_header_for(admin_user)
    payload = {"email": "newbie@corp.com", "role": "builder"}
    resp = await client.post(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/invite",
        json=payload,
        headers=headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "newbie@corp.com"
    assert data["role"] == "builder"
    assert data["workspace_id"] == str(DEFAULT_WORKSPACE_ID)

    # Check persistence in fake db
    assert any(u.email == "newbie@corp.com" for u in fake_db.users.values())
    assert any(m.role == "builder" for m in fake_db.memberships.values())


@pytest.mark.asyncio
async def test_invite_existing_user_creates_membership(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)
    existing_user = UserRow(
        id=uuid.uuid4(),
        email="existing@corp.com",
        name="Existing User",
        created_at=NOW,
        updated_at=NOW,
    )
    fake_db.add(existing_user)

    headers = auth_header_for(admin_user)
    payload = {"email": "existing@corp.com", "role": "operator"}
    resp = await client.post(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/invite",
        json=payload,
        headers=headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["email"] == "existing@corp.com"
    assert data["role"] == "operator"
    assert data["user_id"] == str(existing_user.id)


@pytest.mark.asyncio
async def test_invite_duplicate_member_returns_409(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)
    seed_user_and_membership(fake_db, WorkspaceRole.VIEWER, email="already@corp.com")

    headers = auth_header_for(admin_user)
    payload = {"email": "already@corp.com", "role": "viewer"}
    resp = await client.post(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/invite",
        json=payload,
        headers=headers,
    )
    assert resp.status_code == 409
    data = resp.json()
    assert data["code"] == "member_already_exists"


@pytest.mark.asyncio
async def test_invite_invalid_email_returns_422(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)

    headers = auth_header_for(admin_user)
    resp = await client.post(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/invite",
        json={"email": "not-an-email", "role": "viewer"},
        headers=headers,
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "member_invalid"


@pytest.mark.asyncio
async def test_invite_forbidden_for_non_admin(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    builder_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.BUILDER)

    headers = auth_header_for(builder_user)
    resp = await client.post(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/invite",
        json={"email": "test@corp.com", "role": "viewer"},
        headers=headers,
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "insufficient_permissions"


@pytest.mark.asyncio
async def test_update_member_role_success(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)
    _, target_mem = seed_user_and_membership(fake_db, WorkspaceRole.VIEWER, email="target@corp.com")

    headers = auth_header_for(admin_user)
    resp = await client.patch(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/{target_mem.id}",
        json={"role": "operator"},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == str(target_mem.id)
    assert data["role"] == "operator"


@pytest.mark.asyncio
async def test_update_member_role_prevent_demoting_last_admin(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, admin_mem = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)

    headers = auth_header_for(admin_user)
    resp = await client.patch(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/{admin_mem.id}",
        json={"role": "viewer"},
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "cannot_remove_last_admin"


@pytest.mark.asyncio
async def test_update_member_role_allowed_if_multiple_admins(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin1, mem1 = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN, email="admin1@corp.com")
    seed_user_and_membership(fake_db, WorkspaceRole.ADMIN, email="admin2@corp.com")

    headers = auth_header_for(admin1)
    resp = await client.patch(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/{mem1.id}",
        json={"role": "builder"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "builder"


@pytest.mark.asyncio
async def test_delete_member_success(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)
    _, target_mem = seed_user_and_membership(
        fake_db, WorkspaceRole.VIEWER, email="remove-me@corp.com"
    )

    headers = auth_header_for(admin_user)
    resp = await client.delete(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/{target_mem.id}",
        headers=headers,
    )
    assert resp.status_code == 204
    assert target_mem.id not in fake_db.memberships


@pytest.mark.asyncio
async def test_delete_member_prevent_removing_last_admin(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    admin_user, admin_mem = seed_user_and_membership(fake_db, WorkspaceRole.ADMIN)

    headers = auth_header_for(admin_user)
    resp = await client.delete(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/{admin_mem.id}",
        headers=headers,
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "cannot_remove_last_admin"


@pytest.mark.asyncio
async def test_delete_member_forbidden_for_non_admin(
    app: Any, client: AsyncClient, fake_db: InMemoryMembersDb
) -> None:
    operator_user, _ = seed_user_and_membership(fake_db, WorkspaceRole.OPERATOR)
    _, target_mem = seed_user_and_membership(fake_db, WorkspaceRole.VIEWER, email="target@corp.com")

    headers = auth_header_for(operator_user)
    resp = await client.delete(
        f"/api/v1/workspaces/{DEFAULT_WORKSPACE_ID}/members/{target_mem.id}",
        headers=headers,
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "insufficient_permissions"
