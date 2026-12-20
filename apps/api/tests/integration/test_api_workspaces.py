"""Integration tests for Workspace endpoints and tenant resolution against PostgreSQL."""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

pytestmark = pytest.mark.integration


def unique_slug(prefix: str = "ws") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


@pytest.mark.asyncio
async def test_default_workspace_exists_and_resolves() -> None:
    async with await client() as http:
        response = await http.get("/api/v1/workspaces/current")
        assert response.status_code == 200
        body = response.json()
        assert body["slug"] == DEFAULT_WORKSPACE_SLUG
        assert body["id"] == str(DEFAULT_WORKSPACE_ID)


@pytest.mark.asyncio
async def test_create_and_fetch_workspace_round_trip() -> None:
    slug = unique_slug("corp")
    async with await client() as http:
        create_res = await http.post(
            "/api/v1/workspaces",
            json={"name": "Corporation Inc", "slug": slug},
        )
        assert create_res.status_code == 201
        created = create_res.json()
        assert created["slug"] == slug
        ws_id = created["id"]

        # Fetch by slug
        get_res = await http.get(f"/api/v1/workspaces/{slug}")
        assert get_res.status_code == 200
        assert get_res.json()["id"] == ws_id

        # Fetch by ID
        get_id_res = await http.get(f"/api/v1/workspaces/{ws_id}")
        assert get_id_res.status_code == 200
        assert get_id_res.json()["slug"] == slug

        # Current workspace via header
        current_res = await http.get(
            "/api/v1/workspaces/current",
            headers={"X-Workspace-ID": slug},
        )
        assert current_res.status_code == 200
        assert current_res.json()["id"] == ws_id


@pytest.mark.asyncio
async def test_duplicate_slug_conflict() -> None:
    slug = unique_slug("dup")
    async with await client() as http:
        res1 = await http.post(
            "/api/v1/workspaces",
            json={"name": "First", "slug": slug},
        )
        assert res1.status_code == 201

        res2 = await http.post(
            "/api/v1/workspaces",
            json={"name": "Second", "slug": slug},
        )
        assert res2.status_code == 409
        assert res2.json()["code"] == "slug_in_use"
