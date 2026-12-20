"""Unit tests for FastAPI auth dependencies (CurrentUserDep and CurrentMemberDep).

Tests coverage:
- Fallback to mock admin user and member when AUTH_DISABLED=true.
- Rejection (401) on missing/invalid/expired Authorization header when AUTH_DISABLED=false.
- Rejection (403) when user is not a member of the requested workspace.
- Successful resolution of CurrentMember with active role.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import Request

from enxame.api.deps import CurrentMember, get_current_member, get_current_user
from enxame.api.errors import ApiError
from enxame.config import Settings
from enxame.db.models import UserRow, WorkspaceMembershipRow, WorkspaceRow
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    User,
    Workspace,
    WorkspaceRole,
    WorkspaceStatus,
)
from enxame.security.auth import create_access_token


class FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> FakeResult:
        return self

    def first(self) -> Any | None:
        return self._items[0] if self._items else None


class FakeAsyncSession:
    def __init__(self) -> None:
        self.rows: dict[type, dict[Any, Any]] = {
            UserRow: {},
            WorkspaceMembershipRow: {},
            WorkspaceRow: {},
        }

    async def get(self, entity_cls: type, ident: Any) -> Any | None:
        return self.rows.get(entity_cls, {}).get(ident)

    async def execute(self, statement: Any) -> FakeResult:
        # Mock execution for membership query
        return FakeResult(list(self.rows.get(WorkspaceMembershipRow, {}).values()))


def _make_request() -> Request:
    scope = {"type": "http", "state": {}}
    return Request(scope)


def _make_workspace() -> Workspace:
    return Workspace(
        id=DEFAULT_WORKSPACE_ID,
        slug=DEFAULT_WORKSPACE_SLUG,
        name="Default Workspace",
        status=WorkspaceStatus.ACTIVE,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_auth_disabled_returns_dev_user_and_admin_member() -> None:
    settings = Settings(
        auth_disabled=True, database_url="sqlite+aiosqlite://", redis_url="redis://"
    )
    request = _make_request()
    session = FakeAsyncSession()
    workspace = _make_workspace()

    user = await get_current_user(
        request=request,
        session=session,  # type: ignore[arg-type]
        authorization=None,
        settings=settings,
    )
    assert user.email == "admin@enxame.local"
    assert user.id is not None

    member = await get_current_member(
        request=request,
        session=session,  # type: ignore[arg-type]
        user=user,
        workspace=workspace,
        settings=settings,
    )
    assert isinstance(member, CurrentMember)
    assert member.role == WorkspaceRole.ADMIN
    assert member.workspace.id == workspace.id
    assert member.user.id == user.id


@pytest.mark.asyncio
async def test_auth_enabled_missing_header_raises_401() -> None:
    settings = Settings(
        auth_disabled=False, database_url="sqlite+aiosqlite://", redis_url="redis://"
    )
    request = _make_request()
    session = FakeAsyncSession()

    with pytest.raises(ApiError) as exc_info:
        await get_current_user(
            request=request,
            session=session,  # type: ignore[arg-type]
            authorization=None,
            settings=settings,
        )
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "not_authenticated"


@pytest.mark.asyncio
async def test_auth_enabled_expired_token_raises_401() -> None:
    secret = "secret-1234567890-32-bytes-key!!"
    settings = Settings(
        auth_disabled=False,
        jwt_secret=secret,
        database_url="sqlite+aiosqlite://",
        redis_url="redis://",
    )
    request = _make_request()
    session = FakeAsyncSession()

    token = create_access_token(
        user_id=uuid.uuid4(),
        email="test@enxame.ai",
        secret=secret,
        expires_delta=timedelta(seconds=-10),
    )

    with pytest.raises(ApiError) as exc_info:
        await get_current_user(
            request=request,
            session=session,  # type: ignore[arg-type]
            authorization=f"Bearer {token}",
            settings=settings,
        )
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "token_expired"


@pytest.mark.asyncio
async def test_auth_enabled_valid_token_user_not_found_raises_401() -> None:
    secret = "secret-1234567890-32-bytes-key!!"
    settings = Settings(
        auth_disabled=False,
        jwt_secret=secret,
        database_url="sqlite+aiosqlite://",
        redis_url="redis://",
    )
    request = _make_request()
    session = FakeAsyncSession()
    user_id = uuid.uuid4()

    token = create_access_token(
        user_id=user_id,
        email="test@enxame.ai",
        secret=secret,
    )

    with pytest.raises(ApiError) as exc_info:
        await get_current_user(
            request=request,
            session=session,  # type: ignore[arg-type]
            authorization=f"Bearer {token}",
            settings=settings,
        )
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "user_not_found"


@pytest.mark.asyncio
async def test_auth_enabled_valid_user_not_member_raises_403() -> None:
    settings = Settings(
        auth_disabled=False,
        database_url="sqlite+aiosqlite://",
        redis_url="redis://",
    )
    request = _make_request()
    session = FakeAsyncSession()
    user = User(
        id=uuid.uuid4(),
        email="operator@enxame.ai",
        created_at=datetime.now(UTC),
    )
    workspace = _make_workspace()

    # Session has no membership row
    with pytest.raises(ApiError) as exc_info:
        await get_current_member(
            request=request,
            session=session,  # type: ignore[arg-type]
            user=user,
            workspace=workspace,
            settings=settings,
        )
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "forbidden_workspace_access"
