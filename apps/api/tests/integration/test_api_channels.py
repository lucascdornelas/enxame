"""Integration tests for Channel model and endpoints against PostgreSQL."""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import WorkspaceRow

pytestmark = pytest.mark.integration


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


@pytest.mark.asyncio
async def test_channels_round_trip_in_postgres() -> None:
    ws_id = uuid.uuid4()
    ws_slug = f"ws-ch-{ws_id.hex[:6]}"

    async with get_session_factory()() as session:
        session.add(WorkspaceRow(id=ws_id, slug=ws_slug, name="Channel WS", status="active"))
        await session.commit()

    headers = {"X-Workspace-ID": ws_slug}

    async with await client() as http:
        # Create Telegram channel
        payload = {
            "name": "Suporte Telegram",
            "type": "telegram",
            "mode": "autonomous",
            "credentials": {
                "bot_token": "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
                "secret_token": "my-secret-webhook-token",
            },
        }
        res = await http.post("/api/v1/channels", json=payload, headers=headers)
        assert res.status_code == 201
        body = res.json()
        assert body["name"] == "Suporte Telegram"
        assert body["type"] == "telegram"
        assert body["credentials"]["bot_token"] == "********"
        channel_id = body["id"]

        # List channels
        list_res = await http.get("/api/v1/channels", headers=headers)
        assert list_res.status_code == 200
        ids = [c["id"] for c in list_res.json()["items"]]
        assert channel_id in ids

        # Get details
        get_res = await http.get(f"/api/v1/channels/{channel_id}", headers=headers)
        assert get_res.status_code == 200
        assert get_res.json()["id"] == channel_id

        # Delete
        del_res = await http.delete(f"/api/v1/channels/{channel_id}", headers=headers)
        assert del_res.status_code == 204


@pytest.mark.asyncio
async def test_channels_multi_tenant_isolation_in_postgres() -> None:
    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()
    slug_a = f"ws-a-{ws_a.hex[:6]}"
    slug_b = f"ws-b-{ws_b.hex[:6]}"

    async with get_session_factory()() as session:
        session.add(WorkspaceRow(id=ws_a, slug=slug_a, name="WS A", status="active"))
        session.add(WorkspaceRow(id=ws_b, slug=slug_b, name="WS B", status="active"))
        await session.commit()

    headers_a = {"X-Workspace-ID": slug_a}
    headers_b = {"X-Workspace-ID": slug_b}

    async with await client() as http:
        # Create channel in A
        payload = {
            "name": "WhatsApp A",
            "type": "whatsapp",
            "credentials": {
                "phone_number_id": "12345",
                "access_token": "token_a",
                "verify_token": "secret_a",
            },
        }
        res_a = await http.post("/api/v1/channels", json=payload, headers=headers_a)
        assert res_a.status_code == 201
        channel_id_a = res_a.json()["id"]

        # List in B -> does not see channel A
        list_b = await http.get("/api/v1/channels", headers=headers_b)
        assert list_b.status_code == 200
        assert channel_id_a not in [c["id"] for c in list_b.json()["items"]]

        # Cross access from B -> 404
        cross_get = await http.get(f"/api/v1/channels/{channel_id_a}", headers=headers_b)
        assert cross_get.status_code == 404
        assert cross_get.json()["code"] == "channel_not_found"

        cross_del = await http.delete(f"/api/v1/channels/{channel_id_a}", headers=headers_b)
        assert cross_del.status_code == 404
        assert cross_del.json()["code"] == "channel_not_found"


@pytest.mark.asyncio
async def test_channels_credentials_validation_in_postgres() -> None:
    ws_id = uuid.uuid4()
    slug = f"ws-val-{ws_id.hex[:6]}"

    async with get_session_factory()() as session:
        session.add(WorkspaceRow(id=ws_id, slug=slug, name="WS Val", status="active"))
        await session.commit()

    async with await client() as http:
        # Bad WhatsApp payload missing verify_token
        bad_payload = {
            "name": "WhatsApp Invalid",
            "type": "whatsapp",
            "credentials": {
                "phone_number_id": "12345",
                "access_token": "token",
            },
        }
        res = await http.post(
            "/api/v1/channels",
            json=bad_payload,
            headers={"X-Workspace-ID": slug},
        )
        assert res.status_code == 422
        assert res.json()["code"] == "channel_invalid"
