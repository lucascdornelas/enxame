"""The webhook ingress against a real PostgreSQL, where the constraints are.

The unit suite fakes the session, so it can prove what the route *asks* the database to do
but not what the database does about it. Everything here is about the parts only Postgres
decides: that ``uq_thread_messages_channel_message`` actually rejects the second insert, that
two simultaneous deliveries of one turn produce one message rather than two, and that a
thread belongs to the workspace its channel does.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import ChannelRow, ThreadMessageRow, ThreadRow, WorkspaceRow

pytestmark = pytest.mark.integration

APP_SECRET = "meta-app-secret"
VERIFY_TOKEN = "verify-me"


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


def whatsapp_payload(message_id: str, text: str = "Oi", contact: str = "5511999998888") -> bytes:
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "102290129340398",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "contacts": [{"profile": {"name": "Ana"}, "wa_id": contact}],
                                "messages": [
                                    {
                                        "from": contact,
                                        "id": message_id,
                                        "text": {"body": text},
                                        "type": "text",
                                    }
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()


def signed(body: bytes) -> dict[str, str]:
    signature = hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": f"sha256={signature}", "Content-Type": "application/json"}


async def a_channel(**overrides: Any) -> tuple[uuid.UUID, uuid.UUID]:
    """A workspace with one active WhatsApp channel in it. Returns ``(workspace, channel)``."""
    ws_id = uuid.uuid4()
    channel_id = uuid.uuid4()
    async with get_session_factory()() as session:
        session.add(
            WorkspaceRow(id=ws_id, slug=f"ws-hook-{ws_id.hex[:6]}", name="Hook WS", status="active")
        )
        await session.flush()
        session.add(
            ChannelRow(
                id=channel_id,
                workspace_id=ws_id,
                name="WhatsApp",
                type="whatsapp",
                mode="autonomous",
                credentials={
                    "phone_number_id": "106540352242922",
                    "access_token": "EAAtoken",
                    "verify_token": VERIFY_TOKEN,
                    "app_secret": APP_SECRET,
                },
                status=overrides.get("status", "active"),
            )
        )
        await session.commit()
    return ws_id, channel_id


async def count(model: Any, **filters: Any) -> int:
    async with get_session_factory()() as session:
        stmt = select(func.count()).select_from(model)
        for field, value in filters.items():
            stmt = stmt.where(getattr(model, field) == value)
        return (await session.execute(stmt)).scalar_one()


@pytest.mark.asyncio
async def test_a_turn_creates_a_thread_and_a_message_in_postgres(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from enxame.api.routes import channel_webhooks

    monkeypatch.setattr(channel_webhooks, "enqueue_channel_message", lambda message_id: None)
    ws_id, channel_id = await a_channel()
    body = whatsapp_payload("wamid.FIRST")

    async with await client() as http:
        res = await http.post(
            f"/api/v1/channels/{channel_id}/webhook", content=body, headers=signed(body)
        )

    assert res.status_code == 200
    assert res.json()["status"] == "accepted"

    async with get_session_factory()() as session:
        thread = (
            await session.execute(select(ThreadRow).where(ThreadRow.channel_id == channel_id))
        ).scalar_one()
        message = (
            await session.execute(
                select(ThreadMessageRow).where(ThreadMessageRow.channel_id == channel_id)
            )
        ).scalar_one()

    # The workspace came off the channel row, which is the only place it can come from here.
    assert thread.workspace_id == ws_id
    assert message.workspace_id == ws_id
    assert thread.external_contact_id == "5511999998888"
    assert message.direction == "inbound"
    assert message.external_message_id == "wamid.FIRST"
    assert message.media_urls == []


@pytest.mark.asyncio
async def test_the_unique_constraint_refuses_a_second_copy_of_one_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Written straight to the table, bypassing the route: this is the constraint's own test."""
    from sqlalchemy.exc import IntegrityError

    _, channel_id = await a_channel()
    ws_id = await _channel_workspace(channel_id)

    async with get_session_factory()() as session:
        thread = ThreadRow(
            workspace_id=ws_id, channel_id=channel_id, external_contact_id="551100000000"
        )
        session.add(thread)
        await session.flush()
        session.add(
            ThreadMessageRow(
                thread_id=thread.id,
                workspace_id=ws_id,
                channel_id=channel_id,
                direction="inbound",
                external_message_id="wamid.ONLYONCE",
                role="user",
                content="first",
            )
        )
        await session.commit()
        thread_id = thread.id

    async with get_session_factory()() as session:
        session.add(
            ThreadMessageRow(
                thread_id=thread_id,
                workspace_id=ws_id,
                channel_id=channel_id,
                direction="inbound",
                external_message_id="wamid.ONLYONCE",
                role="user",
                content="second",
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()


@pytest.mark.asyncio
async def test_two_simultaneous_deliveries_of_one_turn_leave_one_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The race deduplication exists for, not an edge of it.

    Two identical deliveries arriving at once is precisely what a sender's retry looks like
    when the first response was slow rather than lost. A check-then-insert loses this race;
    the unique index does not.
    """
    from enxame.api.routes import channel_webhooks

    published: list[str] = []
    monkeypatch.setattr(
        channel_webhooks, "enqueue_channel_message", lambda message_id: published.append(message_id)
    )

    _, channel_id = await a_channel()
    body = whatsapp_payload("wamid.RACE")
    headers = signed(body)

    async with await client() as http:
        first, second = await asyncio.gather(
            http.post(f"/api/v1/channels/{channel_id}/webhook", content=body, headers=headers),
            http.post(f"/api/v1/channels/{channel_id}/webhook", content=body, headers=headers),
            return_exceptions=True,
        )

    # Whatever the two responses were individually, the table holds one turn and the agent
    # was asked to answer it at most once.
    assert await count(ThreadMessageRow, channel_id=channel_id) == 1
    assert await count(ThreadRow, channel_id=channel_id) == 1
    assert len(published) <= 1
    assert not isinstance(first, BaseException) or not isinstance(second, BaseException)


@pytest.mark.asyncio
async def test_a_second_turn_from_one_contact_reuses_the_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from enxame.api.routes import channel_webhooks

    monkeypatch.setattr(channel_webhooks, "enqueue_channel_message", lambda message_id: None)
    _, channel_id = await a_channel()

    async with await client() as http:
        for message_id, text in (("wamid.T1", "Oi"), ("wamid.T2", "Ainda aí?")):
            body = whatsapp_payload(message_id, text)
            res = await http.post(
                f"/api/v1/channels/{channel_id}/webhook", content=body, headers=signed(body)
            )
            assert res.status_code == 200

    assert await count(ThreadRow, channel_id=channel_id) == 1
    assert await count(ThreadMessageRow, channel_id=channel_id) == 2


@pytest.mark.asyncio
async def test_a_redelivery_answers_duplicate_and_writes_nothing_new(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from enxame.api.routes import channel_webhooks

    published: list[str] = []
    monkeypatch.setattr(
        channel_webhooks, "enqueue_channel_message", lambda message_id: published.append(message_id)
    )

    _, channel_id = await a_channel()
    body = whatsapp_payload("wamid.RETRY")
    headers = signed(body)

    async with await client() as http:
        first = await http.post(
            f"/api/v1/channels/{channel_id}/webhook", content=body, headers=headers
        )
        second = await http.post(
            f"/api/v1/channels/{channel_id}/webhook", content=body, headers=headers
        )

    assert first.json()["status"] == "accepted"
    assert second.json()["status"] == "duplicate"
    assert second.json()["thread_id"] == first.json()["thread_id"]
    assert await count(ThreadMessageRow, channel_id=channel_id) == 1
    assert len(published) == 1


@pytest.mark.asyncio
async def test_a_forged_signature_writes_nothing_to_postgres() -> None:
    _, channel_id = await a_channel()
    body = whatsapp_payload("wamid.FORGED")
    forged = hmac.new(b"not-the-secret", body, hashlib.sha256).hexdigest()

    async with await client() as http:
        res = await http.post(
            f"/api/v1/channels/{channel_id}/webhook",
            content=body,
            headers={"X-Hub-Signature-256": f"sha256={forged}"},
        )

    assert res.status_code == 401
    assert res.json()["code"] == "webhook_signature_invalid"
    assert await count(ThreadRow, channel_id=channel_id) == 0
    assert await count(ThreadMessageRow, channel_id=channel_id) == 0


@pytest.mark.asyncio
async def test_the_handshake_round_trips_against_a_stored_channel() -> None:
    _, channel_id = await a_channel()

    async with await client() as http:
        ok = await http.get(
            f"/api/v1/channels/{channel_id}/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.challenge": "1158201444",
                "hub.verify_token": VERIFY_TOKEN,
            },
        )
        refused = await http.get(
            f"/api/v1/channels/{channel_id}/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.challenge": "1158201444",
                "hub.verify_token": "wrong",
            },
        )

    assert ok.status_code == 200
    assert ok.text == "1158201444"
    assert refused.status_code == 403


@pytest.mark.asyncio
async def test_deleting_a_channel_takes_its_threads_and_messages_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``ON DELETE CASCADE`` on both foreign keys, which only Postgres can demonstrate."""
    from enxame.api.routes import channel_webhooks

    monkeypatch.setattr(channel_webhooks, "enqueue_channel_message", lambda message_id: None)
    _, channel_id = await a_channel()
    body = whatsapp_payload("wamid.CASCADE")

    async with await client() as http:
        await http.post(
            f"/api/v1/channels/{channel_id}/webhook", content=body, headers=signed(body)
        )

    assert await count(ThreadMessageRow, channel_id=channel_id) == 1

    async with get_session_factory()() as session:
        channel = await session.get(ChannelRow, channel_id)
        await session.delete(channel)
        await session.commit()

    assert await count(ThreadRow, channel_id=channel_id) == 0
    assert await count(ThreadMessageRow, channel_id=channel_id) == 0


async def _channel_workspace(channel_id: uuid.UUID) -> uuid.UUID:
    async with get_session_factory()() as session:
        channel = await session.get(ChannelRow, channel_id)
        assert channel is not None
        return channel.workspace_id
