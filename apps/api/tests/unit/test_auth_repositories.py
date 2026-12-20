"""Unit tests for User and WorkspaceMembership repositories and row mappers."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from enxame.db.models import UserRow, WorkspaceMembershipRow
from enxame.db.repositories import (
    UserRepository,
    WorkspaceMembershipRepository,
    to_membership,
    to_user,
)
from enxame.domain.models import WorkspaceRole


class FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)

    def first(self) -> Any | None:
        return self._items[0] if self._items else None


class FakeAsyncSession:
    def __init__(self) -> None:
        self.added: list[Any] = []
        self.deleted: list[Any] = []
        self.rows: dict[type, dict[uuid.UUID, Any]] = {
            UserRow: {},
            WorkspaceMembershipRow: {},
        }

    def add(self, entity: Any) -> None:
        self.added.append(entity)
        entity_type = type(entity)
        if entity_type not in self.rows:
            self.rows[entity_type] = {}
        self.rows[entity_type][entity.id] = entity

    async def flush(self) -> None:
        pass

    async def get(self, entity_cls: type, ident: Any) -> Any | None:
        return self.rows.get(entity_cls, {}).get(ident)

    async def delete(self, entity: Any) -> None:
        self.deleted.append(entity)
        entity_type = type(entity)
        if entity_type in self.rows and entity.id in self.rows[entity_type]:
            del self.rows[entity_type][entity.id]

    async def execute(self, statement: Any) -> FakeResult:
        return FakeResult([])


def test_to_user_maps_all_fields() -> None:
    now = datetime.now(UTC)
    user_id = uuid.uuid4()
    row = UserRow(
        id=user_id,
        email="test@enxame.ai",
        hashed_password="$2b$12$hashedpassword",
        name="Tester",
        avatar_url="https://avatar.com/1",
        created_at=now,
        updated_at=now,
    )
    user = to_user(row)
    assert user.id == user_id
    assert user.email == "test@enxame.ai"
    assert user.hashed_password == "$2b$12$hashedpassword"
    assert user.name == "Tester"
    assert user.avatar_url == "https://avatar.com/1"
    assert user.created_at == now
    assert user.updated_at == now


def test_to_membership_maps_all_fields() -> None:
    now = datetime.now(UTC)
    mem_id = uuid.uuid4()
    user_id = uuid.uuid4()
    ws_id = uuid.uuid4()
    row = WorkspaceMembershipRow(
        id=mem_id,
        user_id=user_id,
        workspace_id=ws_id,
        role="admin",
        created_at=now,
        updated_at=now,
    )
    membership = to_membership(row)
    assert membership.id == mem_id
    assert membership.user_id == user_id
    assert membership.workspace_id == ws_id
    assert membership.role == WorkspaceRole.ADMIN
    assert membership.created_at == now


@pytest.mark.asyncio
async def test_user_repository_create_and_get() -> None:
    session = FakeAsyncSession()
    repo = UserRepository(session)  # type: ignore[arg-type]

    user = await repo.create(
        email="user@enxame.ai",
        hashed_password="hashed_pw_here",
        name="User A",
    )
    assert user.email == "user@enxame.ai"
    assert user.name == "User A"
    assert user.id is not None

    found = await repo.get(user.id)
    assert found is not None
    assert found.email == "user@enxame.ai"


@pytest.mark.asyncio
async def test_workspace_membership_repository_crud() -> None:
    session = FakeAsyncSession()
    repo = WorkspaceMembershipRepository(session)  # type: ignore[arg-type]

    user_id = uuid.uuid4()
    ws_id = uuid.uuid4()

    membership = await repo.create(
        user_id=user_id,
        workspace_id=ws_id,
        role=WorkspaceRole.BUILDER,
    )
    assert membership.user_id == user_id
    assert membership.workspace_id == ws_id
    assert membership.role == WorkspaceRole.BUILDER

    found = await repo.get_by_id(membership.id)
    assert found is not None
    assert found.id == membership.id

    updated = await repo.update_role(membership.id, WorkspaceRole.ADMIN)
    assert updated is not None
    assert updated.role == WorkspaceRole.ADMIN

    deleted = await repo.delete(membership.id)
    assert deleted is True
    assert await repo.get_by_id(membership.id) is None
