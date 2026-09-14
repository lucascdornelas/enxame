"""Unit tests for Contact Memory REST API endpoints and LGPD purge."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import ContactMemoryRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 13, 14, 0, 0, tzinfo=UTC)
WS_ALPHA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
WS_BETA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")


class FakeContactSession:
    def __init__(self) -> None:
        self.workspaces: dict[uuid.UUID, WorkspaceRow] = {
            DEFAULT_WORKSPACE_ID: WorkspaceRow(
                id=DEFAULT_WORKSPACE_ID,
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
            WS_ALPHA_ID: WorkspaceRow(
                id=WS_ALPHA_ID,
                slug="alpha",
                name="Alpha",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
            WS_BETA_ID: WorkspaceRow(
                id=WS_BETA_ID,
                slug="beta",
                name="Beta",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
        }
        self.memories: dict[uuid.UUID, ContactMemoryRow] = {}

    async def execute(self, statement: Any, params: Any = None) -> Any:
        compiled = statement.compile()
        sql = str(compiled)
        params_dict = compiled.params

        if "FROM workspaces" in sql:
            for val in params_dict.values():
                if isinstance(val, str):
                    for w in self.workspaces.values():
                        if w.slug == val:
                            return FakeResult([w])
            return FakeResult(list(self.workspaces.values()))

        if "DELETE FROM contact_memories" in sql:
            target_ws = None
            target_contact = None
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.workspaces:
                    target_ws = val
                elif isinstance(val, str) and not any(
                    w.slug == val for w in self.workspaces.values()
                ):
                    target_contact = val

            to_delete = [
                mid
                for mid, r in self.memories.items()
                if (target_ws is None or r.workspace_id == target_ws)
                and (target_contact is None or r.external_contact_id == target_contact)
            ]
            for mid in to_delete:
                del self.memories[mid]
            return FakeDeleteResult(len(to_delete))

        if "FROM contact_memories" in sql:
            rows = list(self.memories.values())
            # Filter by workspace_id if present
            target_ws: uuid.UUID | None = None
            target_contact: str | None = None
            target_cat: str | None = None

            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.workspaces:
                    target_ws = val
                elif isinstance(val, str):
                    if val in ("preference", "context", "constraint"):
                        target_cat = val
                    elif not any(w.slug == val for w in self.workspaces.values()):
                        target_contact = val

            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]
            if target_contact is not None:
                rows = [r for r in rows if r.external_contact_id == target_contact]
            if target_cat is not None:
                rows = [r for r in rows if r.category == target_cat]

            # Sort descending by created_at, id
            rows.sort(key=lambda r: (r.created_at, r.id), reverse=True)
            return FakeResult(rows)

        return FakeResult([], rowcount=0)

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is ContactMemoryRow:
            return self.memories.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, ContactMemoryRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            if instance.updated_at is None:
                instance.updated_at = NOW
            self.memories[instance.id] = instance

    async def delete(self, instance: Any) -> None:
        if isinstance(instance, ContactMemoryRow) and instance.id in self.memories:
            del self.memories[instance.id]

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass


class FakeResult:
    def __init__(self, rows: list[Any], rowcount: int = 0) -> None:
        self._rows = rows
        self.rowcount = rowcount

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def __iter__(self) -> Any:
        return iter(self._rows)


class FakeDeleteResult:
    def __init__(self, rowcount: int) -> None:
        self.rowcount = rowcount


@pytest.fixture
def fake_session() -> FakeContactSession:
    return FakeContactSession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakeContactSession) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    application = main.create_app()
    application.dependency_overrides[get_session] = lambda: fake_session
    return application


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_crud_contact_memories(http: AsyncClient, fake_session: FakeContactSession) -> None:
    contact_id = "user_42"

    # 1. Initially empty
    res = await http.get(f"/api/v1/contacts/{contact_id}/memories")
    assert res.status_code == 200
    data = res.json()
    assert data["items"] == []

    # 2. Add memory (POST)
    payload = {
        "fact": "Customer prefers billing on the 10th of each month",
        "category": "preference",
    }
    res = await http.post(f"/api/v1/contacts/{contact_id}/memories", json=payload)
    assert res.status_code == 201
    created = res.json()
    assert created["external_contact_id"] == contact_id
    assert created["fact"] == payload["fact"]
    assert created["category"] == "preference"
    memory_id = created["id"]

    # 3. List contains newly created memory
    res = await http.get(f"/api/v1/contacts/{contact_id}/memories")
    assert res.status_code == 200
    data = res.json()
    assert len(data["items"]) == 1
    assert data["items"][0]["id"] == memory_id

    # 4. Update memory (PATCH)
    patch_payload = {
        "fact": "Customer prefers billing on the 15th of each month",
        "category": "preference",
    }
    res = await http.patch(
        f"/api/v1/contacts/{contact_id}/memories/{memory_id}", json=patch_payload
    )
    assert res.status_code == 200
    updated = res.json()
    assert updated["fact"] == "Customer prefers billing on the 15th of each month"

    # 5. Delete single memory (DELETE)
    res = await http.delete(f"/api/v1/contacts/{contact_id}/memories/{memory_id}")
    assert res.status_code == 204

    # 6. Verify deleted
    res = await http.get(f"/api/v1/contacts/{contact_id}/memories")
    assert res.status_code == 200
    assert len(res.json()["items"]) == 0


@pytest.mark.asyncio
async def test_lgpd_purge_memories(http: AsyncClient, fake_session: FakeContactSession) -> None:
    target_contact = "user_lgpd"
    other_contact = "user_keep"

    # Create 2 memories for target_contact and 1 for other_contact
    await http.post(
        f"/api/v1/contacts/{target_contact}/memories",
        json={"fact": "Fact 1", "category": "context"},
    )
    await http.post(
        f"/api/v1/contacts/{target_contact}/memories",
        json={"fact": "Fact 2", "category": "constraint"},
    )
    await http.post(
        f"/api/v1/contacts/{other_contact}/memories",
        json={"fact": "Fact keep", "category": "preference"},
    )

    # Purge target_contact
    res = await http.delete(f"/api/v1/contacts/{target_contact}/memories")
    assert res.status_code == 200
    data = res.json()
    assert data["purged_count"] == 2
    assert data["external_contact_id"] == target_contact

    # Verify target_contact has 0 memories
    res = await http.get(f"/api/v1/contacts/{target_contact}/memories")
    assert res.status_code == 200
    assert len(res.json()["items"]) == 0

    # Verify other_contact is untouched
    res = await http.get(f"/api/v1/contacts/{other_contact}/memories")
    assert res.status_code == 200
    assert len(res.json()["items"]) == 1


@pytest.mark.asyncio
async def test_workspace_isolation_on_memories_and_purge(
    http: AsyncClient, fake_session: FakeContactSession
) -> None:
    contact_id = "shared_contact_id"

    # Create memory in Workspace Alpha
    res = await http.post(
        f"/api/v1/contacts/{contact_id}/memories",
        headers={"X-Workspace-ID": "alpha"},
        json={"fact": "Alpha memory", "category": "context"},
    )
    assert res.status_code == 201
    alpha_mem_id = res.json()["id"]

    # Beta workspace should NOT see Alpha memory
    res = await http.get(
        f"/api/v1/contacts/{contact_id}/memories",
        headers={"X-Workspace-ID": "beta"},
    )
    assert res.status_code == 200
    assert res.json()["items"] == []

    # Beta cannot delete Alpha memory
    res = await http.delete(
        f"/api/v1/contacts/{contact_id}/memories/{alpha_mem_id}",
        headers={"X-Workspace-ID": "beta"},
    )
    assert res.status_code == 404

    # Purge in Beta does NOT delete Alpha memory
    res = await http.delete(
        f"/api/v1/contacts/{contact_id}/memories",
        headers={"X-Workspace-ID": "beta"},
    )
    assert res.status_code == 200
    assert res.json()["purged_count"] == 0

    # Alpha memory still exists
    res = await http.get(
        f"/api/v1/contacts/{contact_id}/memories",
        headers={"X-Workspace-ID": "alpha"},
    )
    assert res.status_code == 200
    assert len(res.json()["items"]) == 1


@pytest.mark.asyncio
async def test_category_filtering_and_validation(
    http: AsyncClient, fake_session: FakeContactSession
) -> None:
    contact_id = "filter_user"

    await http.post(
        f"/api/v1/contacts/{contact_id}/memories",
        json={"fact": "Prefers dark mode", "category": "preference"},
    )
    await http.post(
        f"/api/v1/contacts/{contact_id}/memories",
        json={"fact": "Customer since 2024", "category": "context"},
    )

    # Filter preference
    res = await http.get(f"/api/v1/contacts/{contact_id}/memories?category=preference")
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) == 1
    assert items[0]["category"] == "preference"

    # Filter constraint
    res = await http.get(f"/api/v1/contacts/{contact_id}/memories?category=constraint")
    assert res.status_code == 200
    assert len(res.json()["items"]) == 0

    # Validation: blank fact
    res = await http.post(
        f"/api/v1/contacts/{contact_id}/memories",
        json={"fact": "   ", "category": "preference"},
    )
    assert res.status_code == 422

    # Validation: invalid category
    res = await http.post(
        f"/api/v1/contacts/{contact_id}/memories",
        json={"fact": "Something", "category": "nonexistent"},
    )
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_not_found_on_unknown_memory(
    http: AsyncClient, fake_session: FakeContactSession
) -> None:
    non_existent = uuid.uuid4()
    contact_id = "some_contact"

    res = await http.patch(
        f"/api/v1/contacts/{contact_id}/memories/{non_existent}",
        json={"fact": "Updated fact"},
    )
    assert res.status_code == 404
    assert res.json()["code"] == "memory_not_found"

    res = await http.delete(f"/api/v1/contacts/{contact_id}/memories/{non_existent}")
    assert res.status_code == 404
    assert res.json()["code"] == "memory_not_found"
