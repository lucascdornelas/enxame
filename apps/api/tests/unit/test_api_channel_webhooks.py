"""The channel webhook ingress, from the sender's side.

Payloads below are trimmed copies of real deliveries: Meta's ``entry/changes/value``
envelope, a Telegram ``Update``, a Zendesk trigger notification. Trimmed rather than
invented, because the whole job of ``services.channel_webhook`` is knowing where in those
shapes the message hides — a payload we made up would test our own guess.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from enxame.api import main
from enxame.api.deps import get_session
from enxame.api.routes import channel_webhooks
from enxame.db.models import ChannelRow, ThreadMessageRow, ThreadRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)
WS_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")

APP_SECRET = "meta-app-secret"
VERIFY_TOKEN = "verify-me"
TELEGRAM_SECRET = "telegram-shared-secret"
ZENDESK_SECRET = "zendesk-signing-secret"

WHATSAPP_PAYLOAD: dict[str, Any] = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {"phone_number_id": "106540352242922"},
                        "contacts": [{"profile": {"name": "Ana Souza"}, "wa_id": "5511999998888"}],
                        "messages": [
                            {
                                "from": "5511999998888",
                                "id": "wamid.HBgNNTUxMTk5OTk5ODg4OBUCABIYE",
                                "timestamp": "1757764800",
                                "text": {"body": "Qual o status do meu pedido?"},
                                "type": "text",
                            }
                        ],
                    },
                }
            ],
        }
    ],
}

# A delivery receipt: the same webhook, the same envelope, no ``messages`` key. Meta sends
# several of these for every message, and treating one as a turn would run the agent against
# an empty prompt.
WHATSAPP_STATUS_PAYLOAD: dict[str, Any] = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "102290129340398",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messaging_product": "whatsapp",
                        "metadata": {"phone_number_id": "106540352242922"},
                        "statuses": [
                            {
                                "id": "wamid.HBgNNTUxMTk5OTk5ODg4OBUCABIYE",
                                "status": "delivered",
                                "recipient_id": "5511999998888",
                            }
                        ],
                    },
                }
            ],
        }
    ],
}

TELEGRAM_PAYLOAD: dict[str, Any] = {
    "update_id": 987654321,
    "message": {
        "message_id": 42,
        "from": {"id": 55511122, "is_bot": False, "first_name": "Ana", "username": "anasouza"},
        "chat": {"id": 55511122, "first_name": "Ana", "type": "private"},
        "date": 1757764800,
        "text": "Bom dia, preciso de ajuda",
    },
}

ZENDESK_PAYLOAD: dict[str, Any] = {
    "ticket_id": 35436,
    "comment_id": 9001,
    "comment_body": "Ainda estou aguardando retorno",
    "requester": {"id": 1234, "name": "Ana Souza", "email": "ana@example.com"},
}


class FakeWebhookSession:
    """Enough of ``AsyncSession`` for the ingress: channels in, threads and messages out."""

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
            WS_ID: WorkspaceRow(
                id=WS_ID,
                slug="alpha",
                name="Alpha",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
        }
        self.channels: dict[uuid.UUID, ChannelRow] = {}
        self.threads: dict[uuid.UUID, ThreadRow] = {}
        self.messages: dict[uuid.UUID, ThreadMessageRow] = {}
        self.commits = 0

    async def execute(self, statement: Any, params: Any = None) -> Any:
        sql = str(statement.compile())
        bound = statement.compile().params

        if "FROM threads" in sql:
            rows = [
                t
                for t in self.threads.values()
                if all(
                    getattr(t, field) == value
                    for field, value in (
                        ("channel_id", bound.get("channel_id_1")),
                        ("external_contact_id", bound.get("external_contact_id_1")),
                    )
                    if value is not None
                )
            ]
            return FakeResult(rows)

        if "FROM thread_messages" in sql:
            rows = [
                m
                for m in self.messages.values()
                if all(
                    getattr(m, field) == value
                    for field, value in (
                        ("channel_id", bound.get("channel_id_1")),
                        ("external_message_id", bound.get("external_message_id_1")),
                        ("thread_id", bound.get("thread_id_1")),
                    )
                    if value is not None
                )
            ]
            return FakeResult(rows)

        return FakeResult([])

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is ChannelRow:
            return self.channels.get(ident)
        if entity is ThreadRow:
            return self.threads.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if instance.id is None:
            instance.id = uuid.uuid4()
        if getattr(instance, "created_at", None) is None:
            instance.created_at = NOW
        if isinstance(instance, ThreadRow):
            for existing_t in self.threads.values():
                if (
                    existing_t.channel_id == instance.channel_id
                    and existing_t.external_contact_id == instance.external_contact_id
                ):
                    raise IntegrityError("unique constraint", params=None, orig=Exception("unique"))
            if instance.updated_at is None:
                instance.updated_at = NOW
            if instance.last_message_at is None:
                instance.last_message_at = NOW
            self.threads[instance.id] = instance
        elif isinstance(instance, ThreadMessageRow):
            for existing_m in self.messages.values():
                if (
                    existing_m.channel_id == instance.channel_id
                    and existing_m.external_message_id == instance.external_message_id
                ):
                    raise IntegrityError("unique constraint", params=None, orig=Exception("unique"))
            self.messages[instance.id] = instance

    @asynccontextmanager
    async def begin_nested(self) -> AsyncIterator[None]:
        yield

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        pass

    async def delete(self, instance: Any) -> None:
        pass


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def __iter__(self) -> Any:
        return iter(self._rows)


@pytest.fixture
def fake_session() -> FakeWebhookSession:
    return FakeWebhookSession()


@pytest.fixture
def published() -> list[str]:
    return []


@pytest.fixture
def thread_events() -> list[Any]:
    return []


@pytest.fixture
def app(
    monkeypatch: pytest.MonkeyPatch,
    fake_session: FakeWebhookSession,
    published: list[str],
    thread_events: list[Any],
) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    # The one seam that keeps Celery — and the agent runtime behind it — out of these tests.
    monkeypatch.setattr(
        channel_webhooks, "enqueue_channel_message", lambda message_id: published.append(message_id)
    )

    async def fake_publish_thread_event(ws_id: Any, ev: Any) -> None:
        thread_events.append(ev)

    monkeypatch.setattr(
        channel_webhooks, "publish_thread_event", fake_publish_thread_event, raising=False
    )

    application = main.create_app()
    application.dependency_overrides[get_session] = lambda: fake_session
    return application


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


def make_channel(
    session: FakeWebhookSession, channel_type: str, credentials: dict[str, Any], **overrides: Any
) -> ChannelRow:
    row = ChannelRow(
        id=uuid.uuid4(),
        workspace_id=WS_ID,
        name=f"{channel_type} channel",
        type=channel_type,
        mode="autonomous",
        credentials=credentials,
        status=overrides.get("status", "active"),
        created_at=NOW,
        updated_at=NOW,
    )
    session.channels[row.id] = row
    return row


def whatsapp_channel(session: FakeWebhookSession, **overrides: Any) -> ChannelRow:
    return make_channel(
        session,
        "whatsapp",
        {
            "phone_number_id": "106540352242922",
            "access_token": "EAAtoken",
            "verify_token": VERIFY_TOKEN,
            "app_secret": APP_SECRET,
        },
        **overrides,
    )


def sign_whatsapp(body: bytes) -> str:
    return "sha256=" + hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()


def sign_zendesk(body: bytes, timestamp: str) -> str:
    digest = hmac.new(ZENDESK_SECRET.encode(), timestamp.encode() + body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def body_of(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload).encode()


# --- handshake --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_handshake_echoes_the_challenge_as_bare_text(
    http: AsyncClient, fake_session: FakeWebhookSession
) -> None:
    channel = whatsapp_channel(fake_session)

    res = await http.get(
        f"/api/v1/channels/{channel.id}/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.challenge": "1158201444",
            "hub.verify_token": VERIFY_TOKEN,
        },
    )

    assert res.status_code == 200
    # Bare, unquoted, no JSON envelope: Meta compares the body byte for byte.
    assert res.text == "1158201444"


@pytest.mark.asyncio
async def test_handshake_with_the_wrong_token_is_refused(
    http: AsyncClient, fake_session: FakeWebhookSession
) -> None:
    channel = whatsapp_channel(fake_session)

    res = await http.get(
        f"/api/v1/channels/{channel.id}/webhook",
        params={
            "hub.mode": "subscribe",
            "hub.challenge": "1158201444",
            "hub.verify_token": "not-the-token",
        },
    )

    assert res.status_code == 403
    assert "1158201444" not in res.text


@pytest.mark.asyncio
async def test_handshake_for_an_unknown_channel_is_a_404(http: AsyncClient) -> None:
    res = await http.get(
        f"/api/v1/channels/{uuid.uuid4()}/webhook",
        params={"hub.mode": "subscribe", "hub.challenge": "x", "hub.verify_token": VERIFY_TOKEN},
    )
    assert res.status_code == 404


# --- signatures -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_whatsapp_delivery_with_a_valid_signature_is_accepted(
    http: AsyncClient,
    fake_session: FakeWebhookSession,
    published: list[str],
    thread_events: list[Any],
) -> None:
    channel = whatsapp_channel(fake_session)
    body = body_of(WHATSAPP_PAYLOAD)

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"},
    )

    assert res.status_code == 200
    assert res.json()["status"] == "accepted"
    assert len(published) == 1
    assert len(thread_events) == 1
    assert getattr(thread_events[0], "type", "") == "message_created"
    assert getattr(thread_events[0], "direction", "") == "inbound"

    (thread,) = fake_session.threads.values()
    assert thread.external_contact_id == "5511999998888"
    assert thread.workspace_id == WS_ID
    assert thread.contact_metadata == {"name": "Ana Souza"}

    (message,) = fake_session.messages.values()
    assert message.direction == "inbound"
    assert message.role == "user"
    assert message.content == "Qual o status do meu pedido?"
    assert message.external_message_id == "wamid.HBgNNTUxMTk5OTk5ODg4OBUCABIYE"


@pytest.mark.asyncio
async def test_forged_whatsapp_signature_is_rejected_and_writes_nothing(
    http: AsyncClient, fake_session: FakeWebhookSession, published: list[str]
) -> None:
    channel = whatsapp_channel(fake_session)
    body = body_of(WHATSAPP_PAYLOAD)
    forged = "sha256=" + hmac.new(b"wrong-secret", body, hashlib.sha256).hexdigest()

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": forged, "Content-Type": "application/json"},
    )

    assert res.status_code == 401
    assert fake_session.threads == {}
    assert fake_session.messages == {}
    assert published == []


@pytest.mark.asyncio
async def test_whatsapp_delivery_with_no_signature_header_is_rejected(
    http: AsyncClient, fake_session: FakeWebhookSession
) -> None:
    channel = whatsapp_channel(fake_session)

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body_of(WHATSAPP_PAYLOAD),
        headers={"Content-Type": "application/json"},
    )

    assert res.status_code == 401


@pytest.mark.asyncio
async def test_a_signature_over_different_bytes_does_not_verify(
    http: AsyncClient, fake_session: FakeWebhookSession
) -> None:
    """The signature covers the raw body, so a replayed one does not cover a new payload."""
    channel = whatsapp_channel(fake_session)
    stolen = sign_whatsapp(body_of(WHATSAPP_PAYLOAD))

    tampered = json.loads(json.dumps(WHATSAPP_PAYLOAD))
    tampered["entry"][0]["changes"][0]["value"]["messages"][0]["text"]["body"] = "Cancele tudo"

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body_of(tampered),
        headers={"X-Hub-Signature-256": stolen, "Content-Type": "application/json"},
    )

    assert res.status_code == 401


@pytest.mark.asyncio
async def test_telegram_secret_token_must_match(
    http: AsyncClient, fake_session: FakeWebhookSession, published: list[str]
) -> None:
    channel = make_channel(
        fake_session, "telegram", {"bot_token": "123:ABC", "secret_token": TELEGRAM_SECRET}
    )
    body = body_of(TELEGRAM_PAYLOAD)

    forged = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={
            "X-Telegram-Bot-Api-Secret-Token": "guessed",
            "Content-Type": "application/json",
        },
    )
    assert forged.status_code == 401
    assert published == []

    accepted = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={
            "X-Telegram-Bot-Api-Secret-Token": TELEGRAM_SECRET,
            "Content-Type": "application/json",
        },
    )
    assert accepted.status_code == 200

    (thread,) = fake_session.threads.values()
    # The chat, not the user: a group is one thread with many senders.
    assert thread.external_contact_id == "55511122"
    (message,) = fake_session.messages.values()
    # ``update_id``, which Telegram guarantees unique per bot, not ``message_id``.
    assert message.external_message_id == "987654321"
    assert message.content == "Bom dia, preciso de ajuda"


@pytest.mark.asyncio
async def test_zendesk_signature_covers_the_timestamp(
    http: AsyncClient, fake_session: FakeWebhookSession
) -> None:
    channel = make_channel(
        fake_session,
        "zendesk",
        {
            "subdomain": "acme",
            "email": "ops@acme.com",
            "api_token": "tok",
            "webhook_signing_secret": ZENDESK_SECRET,
        },
    )
    body = body_of(ZENDESK_PAYLOAD)
    timestamp = "2026-09-13T12:00:00Z"
    signature = sign_zendesk(body, timestamp)

    # Replaying the same signature under a later timestamp fails: the timestamp is signed.
    replayed = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={
            "X-Zendesk-Webhook-Signature": signature,
            "X-Zendesk-Webhook-Signature-Timestamp": "2026-09-13T13:00:00Z",
            "Content-Type": "application/json",
        },
    )
    assert replayed.status_code == 401

    accepted = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={
            "X-Zendesk-Webhook-Signature": signature,
            "X-Zendesk-Webhook-Signature-Timestamp": timestamp,
            "Content-Type": "application/json",
        },
    )
    assert accepted.status_code == 200

    (message,) = fake_session.messages.values()
    # The comment, not the ticket: keying on the ticket makes every reply a duplicate.
    assert message.external_message_id == "35436:9001"
    assert message.content == "Ainda estou aguardando retorno"


@pytest.mark.asyncio
async def test_zendesk_webhook_with_enxame_agent_tag_is_ignored(
    http: AsyncClient, fake_session: FakeWebhookSession, published: list[str]
) -> None:
    channel = make_channel(
        fake_session,
        "zendesk",
        {
            "subdomain": "acme",
            "email": "ops@acme.com",
            "api_token": "tok",
            "webhook_signing_secret": ZENDESK_SECRET,
        },
    )
    payload = dict(ZENDESK_PAYLOAD)
    payload["tags"] = ["enxame_agent", "vip"]
    body = body_of(payload)
    timestamp = "2026-09-13T12:00:00Z"

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={
            "X-Zendesk-Webhook-Signature": sign_zendesk(body, timestamp),
            "X-Zendesk-Webhook-Signature-Timestamp": timestamp,
            "Content-Type": "application/json",
        },
    )
    assert res.status_code == 200
    assert res.json()["status"] == "ignored"
    assert len(fake_session.messages) == 0
    assert len(published) == 0


# --- deduplication ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_redelivered_turn_is_a_duplicate_and_runs_nothing(
    http: AsyncClient, fake_session: FakeWebhookSession, published: list[str]
) -> None:
    channel = whatsapp_channel(fake_session)
    body = body_of(WHATSAPP_PAYLOAD)
    headers = {"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"}

    first = await http.post(f"/api/v1/channels/{channel.id}/webhook", content=body, headers=headers)
    second = await http.post(
        f"/api/v1/channels/{channel.id}/webhook", content=body, headers=headers
    )

    assert first.json()["status"] == "accepted"
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    # The same thread, one message, and the agent asked to run exactly once.
    assert second.json()["thread_id"] == first.json()["thread_id"]
    assert len(fake_session.threads) == 1
    assert len(fake_session.messages) == 1
    assert len(published) == 1


@pytest.mark.asyncio
async def test_a_second_turn_from_the_same_contact_joins_the_existing_thread(
    http: AsyncClient, fake_session: FakeWebhookSession, published: list[str]
) -> None:
    channel = whatsapp_channel(fake_session)

    first_body = body_of(WHATSAPP_PAYLOAD)
    await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=first_body,
        headers={
            "X-Hub-Signature-256": sign_whatsapp(first_body),
            "Content-Type": "application/json",
        },
    )

    followup = json.loads(json.dumps(WHATSAPP_PAYLOAD))
    message = followup["entry"][0]["changes"][0]["value"]["messages"][0]
    message["id"] = "wamid.SECONDTURN"
    message["text"]["body"] = "Obrigada!"
    second_body = body_of(followup)

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=second_body,
        headers={
            "X-Hub-Signature-256": sign_whatsapp(second_body),
            "Content-Type": "application/json",
        },
    )

    assert res.status_code == 200
    assert len(fake_session.threads) == 1
    assert len(fake_session.messages) == 2
    assert len(published) == 2


# --- deliveries that are not turns --------------------------------------------------------


@pytest.mark.asyncio
async def test_a_status_callback_is_acknowledged_without_running_anything(
    http: AsyncClient, fake_session: FakeWebhookSession, published: list[str]
) -> None:
    channel = whatsapp_channel(fake_session)
    body = body_of(WHATSAPP_STATUS_PAYLOAD)

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"},
    )

    assert res.status_code == 200
    assert res.json()["status"] == "ignored"
    assert fake_session.threads == {}
    assert published == []


@pytest.mark.asyncio
async def test_a_body_that_is_not_json_is_acknowledged_rather_than_refused(
    http: AsyncClient, fake_session: FakeWebhookSession, published: list[str]
) -> None:
    """A 400 here is a delivery the sender retries until it disables the subscription."""
    channel = whatsapp_channel(fake_session)
    body = b"<html>not json</html>"

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"},
    )

    assert res.status_code == 200
    assert res.json()["status"] == "ignored"
    assert published == []


# --- reachability -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_paused_channel_answers_the_same_404_as_an_unknown_one(
    http: AsyncClient, fake_session: FakeWebhookSession
) -> None:
    channel = whatsapp_channel(fake_session, status="paused")
    body = body_of(WHATSAPP_PAYLOAD)

    paused = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"},
    )
    unknown = await http.post(
        f"/api/v1/channels/{uuid.uuid4()}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"},
    )

    assert paused.status_code == unknown.status_code == 404
    # The same sentence for both, so the endpoint is not an oracle for which ids are real.
    assert paused.json()["detail"] == unknown.json()["detail"]


@pytest.mark.asyncio
async def test_the_workspace_comes_off_the_channel_not_the_header(
    http: AsyncClient, fake_session: FakeWebhookSession
) -> None:
    """An external sender does not get to choose which tenant its message lands in."""
    channel = whatsapp_channel(fake_session)
    body = body_of(WHATSAPP_PAYLOAD)

    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={
            "X-Hub-Signature-256": sign_whatsapp(body),
            "X-Workspace-ID": str(DEFAULT_WORKSPACE_ID),
            "Content-Type": "application/json",
        },
    )

    assert res.status_code == 200
    (thread,) = fake_session.threads.values()
    (message,) = fake_session.messages.values()
    assert thread.workspace_id == WS_ID
    assert message.workspace_id == WS_ID


# --- queueing ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_broker_failure_still_acknowledges_and_keeps_the_message(
    http: AsyncClient,
    fake_session: FakeWebhookSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    channel = whatsapp_channel(fake_session)

    def explode(message_id: str) -> None:
        raise RuntimeError("broker unreachable")

    monkeypatch.setattr(channel_webhooks, "enqueue_channel_message", explode)

    body = body_of(WHATSAPP_PAYLOAD)
    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"},
    )

    assert res.status_code == 200
    res_data = res.json()
    assert res_data["status"] == "accepted"
    assert res_data["thread_id"] == str(next(iter(fake_session.threads)))
    assert res_data["queued"] is False
    assert "message_id" in res_data
    # Recorded despite the failure: the turn is recoverable, and a 500 would only buy a
    # redelivery this endpoint deduplicates away.
    assert len(fake_session.messages) == 1


@pytest.mark.asyncio
async def test_the_message_is_committed_before_it_is_published(
    http: AsyncClient, fake_session: FakeWebhookSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker must never be handed the id of a row that is not durable yet."""
    channel = whatsapp_channel(fake_session)
    commits_at_publish: list[int] = []

    monkeypatch.setattr(
        channel_webhooks,
        "enqueue_channel_message",
        lambda message_id: commits_at_publish.append(fake_session.commits),
    )

    body = body_of(WHATSAPP_PAYLOAD)
    await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"},
    )

    assert commits_at_publish == [1]


@pytest.mark.asyncio
async def test_webhook_inbound_when_thread_assigned_to_human_records_message_but_does_not_queue_agent(
    http: AsyncClient, fake_session: FakeWebhookSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When thread is assigned to human operator, message is persisted but agent is not queued."""
    channel = whatsapp_channel(fake_session)

    # Pre-create thread assigned to human
    thread = ThreadRow(
        id=uuid.uuid4(),
        workspace_id=channel.workspace_id,
        channel_id=channel.id,
        external_contact_id="5511999998888",
        contact_metadata={"profile": {"name": "Ana Souza"}},
        status="open",
        assigned_to="human",
        last_message_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    fake_session.threads[thread.id] = thread

    enqueued: list[str] = []
    monkeypatch.setattr(channel_webhooks, "enqueue_channel_message", enqueued.append)

    body = body_of(WHATSAPP_PAYLOAD)
    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"X-Hub-Signature-256": sign_whatsapp(body), "Content-Type": "application/json"},
    )

    assert res.status_code == 200
    res_data2 = res.json()
    assert res_data2["status"] == "accepted"
    assert res_data2["thread_id"] == str(thread.id)
    assert res_data2["queued"] is False
    assert "message_id" in res_data2
    # Message recorded in DB
    assert len(fake_session.messages) == 1
    # Celery task was NOT enqueued
    assert len(enqueued) == 0


@pytest.mark.asyncio
async def test_sandbox_channel_webhook_bypasses_signature_verification(
    http: AsyncClient, fake_session: FakeWebhookSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sandbox channel accepts deliveries without requiring HMAC headers."""
    channel = whatsapp_channel(fake_session)
    channel.is_sandbox = True

    enqueued: list[str] = []
    monkeypatch.setattr(channel_webhooks, "enqueue_channel_message", enqueued.append)

    body = body_of(WHATSAPP_PAYLOAD)
    # Posting without any X-Hub-Signature header
    res = await http.post(
        f"/api/v1/channels/{channel.id}/webhook",
        content=body,
        headers={"Content-Type": "application/json"},
    )

    assert res.status_code == 200
    assert res.json()["status"] == "accepted"
    assert len(fake_session.messages) == 1


@pytest.mark.asyncio
async def test_simulate_channel_message_records_turn_and_enqueues_agent(
    http: AsyncClient, fake_session: FakeWebhookSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """POST /channels/{channel_id}/simulate injects a simulated customer turn and queues agent."""
    channel = whatsapp_channel(fake_session)

    enqueued: list[str] = []
    monkeypatch.setattr(channel_webhooks, "enqueue_channel_message", enqueued.append)

    res = await http.post(
        f"/api/v1/channels/{channel.id}/simulate",
        json={
            "external_contact_id": "+5511999991111",
            "content": "Simulated customer turn",
            "media_urls": ["data:audio/webm;base64,GkXfo59ChoEBQveBAULygQ8="],
            "contact_metadata": {"name": "Simulated Customer"},
        },
    )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "accepted"
    assert data["queued"] is True
    assert "thread_id" in data
    assert "message_id" in data

    assert len(fake_session.messages) == 1
    msg = next(iter(fake_session.messages.values()))
    assert msg.content == "Simulated customer turn"
    assert msg.direction == "inbound"
    assert msg.role == "user"
    assert msg.media_urls == ["data:audio/webm;base64,GkXfo59ChoEBQveBAULygQ8="]
    assert len(enqueued) == 1


@pytest.mark.asyncio
async def test_simulate_channel_message_when_thread_is_human_skips_agent(
    http: AsyncClient, fake_session: FakeWebhookSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Simulating a message when thread is assigned to human operator records message without queuing agent."""
    channel = whatsapp_channel(fake_session)

    # Pre-create human-assigned thread
    thread = ThreadRow(
        id=uuid.uuid4(),
        workspace_id=channel.workspace_id,
        channel_id=channel.id,
        external_contact_id="+5511999992222",
        contact_metadata={"name": "Human Client"},
        status="open",
        assigned_to="human",
        last_message_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    fake_session.threads[thread.id] = thread

    enqueued: list[str] = []
    monkeypatch.setattr(channel_webhooks, "enqueue_channel_message", enqueued.append)

    res = await http.post(
        f"/api/v1/channels/{channel.id}/simulate",
        json={
            "external_contact_id": "+5511999992222",
            "content": "Need urgent operator assistance",
        },
    )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "accepted"
    assert data["queued"] is False
    assert len(fake_session.messages) == 1
    assert len(enqueued) == 0

