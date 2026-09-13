"""Tests for the workspace routes and WorkspaceDep tenant resolution.

Tested against a session double rather than a live database: the routes own
status code translation, slug uniqueness handling and tenant resolution.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import WorkspaceRow
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
)

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)
ALPHA_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000001")
BETA_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000002")


def make_workspace_row(
    workspace_id: uuid.UUID = ALPHA_ID,
    slug: str = "alpha",
    name: str = "Workspace Alpha",
    status: str = "active",
) -> WorkspaceRow:
    row = WorkspaceRow(
        id=workspace_id,
        slug=slug,
        name=name,
        status=status,
    )
    row.created_at = NOW
    row.updated_at = NOW
    return row


class FakeResult:
    def __init__(self, rows: list[WorkspaceRow]) -> None:
        self._rows = rows

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[WorkspaceRow]:
        return list(self._rows)

    def first(self) -> WorkspaceRow | None:
        return self._rows[0] if self._rows else None


class FakeWorkspaceSession:
    """A session double holding workspaces in memory."""

    def __init__(self, rows: list[WorkspaceRow] | None = None) -> None:
        self.rows: dict[uuid.UUID, WorkspaceRow] = {r.id: r for r in (rows or [])}
        self.committed = False

    async def execute(self, statement: Any, params: Any = None) -> FakeResult:
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        if "workspaces.slug =" in compiled:
            for row in self.rows.values():
                if f"'{row.slug}'" in compiled:
                    return FakeResult([row])
            return FakeResult([])
        return FakeResult(list(self.rows.values()))

    async def get(self, entity: Any, ident: Any) -> WorkspaceRow | None:
        if isinstance(ident, uuid.UUID):
            return self.rows.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, WorkspaceRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if any(r.slug == instance.slug and r.id != instance.id for r in self.rows.values()):
                raise IntegrityError("duplicate slug", {}, Exception("unique constraint violation"))
            if instance.created_at is None:
                instance.created_at = NOW
            if instance.updated_at is None:
                instance.updated_at = NOW
            self.rows[instance.id] = instance

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        pass


@pytest.fixture
def fake_session() -> FakeWorkspaceSession:
    default_row = make_workspace_row(
        workspace_id=DEFAULT_WORKSPACE_ID,
        slug=DEFAULT_WORKSPACE_SLUG,
        name="Default Workspace",
    )
    return FakeWorkspaceSession([default_row])


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakeWorkspaceSession) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_session
    return app


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_list_workspaces_returns_registered_tenants(http: AsyncClient) -> None:
    response = await http.get("/api/v1/workspaces")
    assert response.status_code == 200
    data = response.json()
    assert len(data) >= 1
    assert data[0]["slug"] == "default"


@pytest.mark.asyncio
async def test_create_workspace_succeeds(http: AsyncClient) -> None:
    response = await http.post(
        "/api/v1/workspaces",
        json={"name": "Empresa X", "slug": "empresa-x"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["slug"] == "empresa-x"
    assert body["name"] == "Empresa X"
    assert body["status"] == "active"
    assert "id" in body


@pytest.mark.asyncio
async def test_create_workspace_rejects_duplicate_slug(http: AsyncClient) -> None:
    await http.post(
        "/api/v1/workspaces",
        json={"name": "Empresa X", "slug": "empresa-x"},
    )
    response = await http.post(
        "/api/v1/workspaces",
        json={"name": "Outra Empresa", "slug": "empresa-x"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "slug_in_use"


@pytest.mark.asyncio
async def test_create_workspace_rejects_invalid_slug(http: AsyncClient) -> None:
    response = await http.post(
        "/api/v1/workspaces",
        json={"name": "Empresa Invalida", "slug": "Empresa Com Espaco!"},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_get_workspace_by_id_and_slug(http: AsyncClient) -> None:
    created = (await http.post("/api/v1/workspaces", json={"name": "Beta", "slug": "beta"})).json()
    ws_id = created["id"]

    # By slug
    res_slug = await http.get("/api/v1/workspaces/beta")
    assert res_slug.status_code == 200
    assert res_slug.json()["id"] == ws_id

    # By ID
    res_id = await http.get(f"/api/v1/workspaces/{ws_id}")
    assert res_id.status_code == 200
    assert res_id.json()["slug"] == "beta"

    # Not found
    res_not_found = await http.get("/api/v1/workspaces/inexistente")
    assert res_not_found.status_code == 404


@pytest.mark.asyncio
async def test_current_workspace_defaults_without_header(http: AsyncClient) -> None:
    res = await http.get("/api/v1/workspaces/current")
    assert res.status_code == 200
    assert res.json()["slug"] == "default"
    assert res.json()["id"] == str(DEFAULT_WORKSPACE_ID)


@pytest.mark.asyncio
async def test_current_workspace_resolves_from_header_slug_and_uuid(http: AsyncClient) -> None:
    created = (
        await http.post("/api/v1/workspaces", json={"name": "Gamma", "slug": "gamma"})
    ).json()
    ws_id = created["id"]

    # By slug
    res_slug = await http.get("/api/v1/workspaces/current", headers={"X-Workspace-ID": "gamma"})
    assert res_slug.status_code == 200
    assert res_slug.json()["id"] == ws_id

    # By UUID
    res_uuid = await http.get("/api/v1/workspaces/current", headers={"X-Workspace-ID": ws_id})
    assert res_uuid.status_code == 200
    assert res_uuid.json()["slug"] == "gamma"


@pytest.mark.asyncio
async def test_current_workspace_rejects_nonexistent_and_suspended(
    http: AsyncClient, fake_session: FakeWorkspaceSession
) -> None:
    # Nonexistent
    res_not_found = await http.get(
        "/api/v1/workspaces/current", headers={"X-Workspace-ID": "nao-existe"}
    )
    assert res_not_found.status_code == 404
    assert res_not_found.json()["code"] == "workspace_not_found"

    # Suspended
    suspended_id = uuid.UUID("0192f0c0-0000-7000-8000-000000000099")
    fake_session.rows[suspended_id] = make_workspace_row(
        workspace_id=suspended_id, slug="bloqueado", status="suspended"
    )
    res_suspended = await http.get(
        "/api/v1/workspaces/current", headers={"X-Workspace-ID": "bloqueado"}
    )
    assert res_suspended.status_code == 403
    assert res_suspended.json()["code"] == "workspace_suspended"
