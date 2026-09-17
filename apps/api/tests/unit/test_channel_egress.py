"""Tests for external messaging egress adapters (WhatsApp Cloud API & Telegram Bot API)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from enxame.db.models import ChannelRow, ThreadRow
from enxame.domain.models import ChannelMode, ChannelType
from enxame.services.channel_egress import (
    ChannelDeliveryError,
    WhatsAppWindowExpiredError,
    dispatch_channel_egress,
    dispatch_channel_message,
    send_intercom_reply,
    send_telegram_message,
    send_whatsapp_message,
    send_zendesk_comment,
)
from tests.unit.test_channel_pipeline import FakePipelineBus, FakePipelineSession

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)


@pytest.mark.asyncio
@respx.mock
async def test_whatsapp_send_success() -> None:
    phone_id = "106540352242922"
    token = "meta-access-token"
    creds = {
        "phone_number_id": phone_id,
        "access_token": token,
        "verify_token": "ver",
    }

    route = respx.post(f"https://graph.facebook.com/v20.0/{phone_id}/messages").respond(
        status_code=200,
        json={"messaging_product": "whatsapp", "messages": [{"id": "wamid.OUTBOUND123"}]},
    )

    last_inbound = NOW - timedelta(hours=2)
    msg_id = await send_whatsapp_message(
        credentials=creds,
        recipient="5511999998888",
        text="Seu pedido está a caminho!",
        last_inbound_at=last_inbound,
        now=NOW,
    )

    assert msg_id == "wamid.OUTBOUND123"
    assert route.called
    req = route.calls.last.request
    assert req.headers["Authorization"] == f"Bearer {token}"
    assert req.headers["Content-Type"] == "application/json"
    body = req.read().decode()
    assert '"messaging_product":"whatsapp"' in body
    assert '"to":"5511999998888"' in body
    assert (
        '"body":"Seu pedido est\\u00e1 a caminho!"' in body or "Seu pedido está a caminho!" in body
    )


@pytest.mark.asyncio
@respx.mock
async def test_whatsapp_refuses_when_24h_window_expired() -> None:
    phone_id = "106540352242922"
    creds = {
        "phone_number_id": phone_id,
        "access_token": "tok",
        "verify_token": "ver",
    }

    route = respx.post(f"https://graph.facebook.com/v20.0/{phone_id}/messages")

    expired_inbound = NOW - timedelta(hours=24, minutes=5)
    with pytest.raises(WhatsAppWindowExpiredError) as exc_info:
        await send_whatsapp_message(
            credentials=creds,
            recipient="5511999998888",
            text="Olá!",
            last_inbound_at=expired_inbound,
            now=NOW,
        )

    assert "24-hour window" in str(exc_info.value)
    assert not route.called


@pytest.mark.asyncio
@respx.mock
async def test_whatsapp_handles_api_error() -> None:
    phone_id = "106540352242922"
    creds = {
        "phone_number_id": phone_id,
        "access_token": "bad-token",
        "verify_token": "ver",
    }

    respx.post(f"https://graph.facebook.com/v20.0/{phone_id}/messages").respond(
        status_code=401,
        json={
            "error": {
                "message": "Invalid OAuth access token",
                "type": "OAuthException",
                "code": 190,
            }
        },
    )

    with pytest.raises(ChannelDeliveryError) as exc_info:
        await send_whatsapp_message(
            credentials=creds,
            recipient="5511999998888",
            text="Olá!",
            last_inbound_at=NOW - timedelta(hours=1),
            now=NOW,
        )

    assert "190" in str(exc_info.value) or "Invalid OAuth" in str(exc_info.value)


@pytest.mark.asyncio
@respx.mock
async def test_telegram_send_success_with_markdown() -> None:
    bot_token = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
    creds = {"bot_token": bot_token}

    route = respx.post(f"https://api.telegram.org/bot{bot_token}/sendMessage").respond(
        status_code=200,
        json={"ok": True, "result": {"message_id": 987}},
    )

    msg_id = await send_telegram_message(
        credentials=creds,
        chat_id="55511122",
        text="*Olá*, como posso ajudar?",
    )

    assert msg_id == "987"
    assert route.called
    req = route.calls.last.request
    body = req.read().decode()
    assert '"chat_id":"55511122"' in body
    assert '"parse_mode":"Markdown"' in body


@pytest.mark.asyncio
@respx.mock
async def test_telegram_retries_without_markdown_on_entity_parse_error() -> None:
    bot_token = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
    creds = {"bot_token": bot_token}

    route = respx.post(f"https://api.telegram.org/bot{bot_token}/sendMessage")
    route.side_effect = [
        httpx.Response(
            400,
            json={"ok": False, "description": "Bad Request: can't parse entities: unmatched *"},
        ),
        httpx.Response(200, json={"ok": True, "result": {"message_id": 988}}),
    ]

    msg_id = await send_telegram_message(
        credentials=creds,
        chat_id="55511122",
        text="Preço: R$ 10*20_invalid",
    )

    assert msg_id == "988"
    assert route.call_count == 2
    first_body = route.calls[0].request.read().decode()
    second_body = route.calls[1].request.read().decode()
    assert '"parse_mode":"Markdown"' in first_body
    assert "parse_mode" not in second_body


@pytest.mark.asyncio
@respx.mock
async def test_dispatch_channel_message() -> None:
    phone_id = "106540352242922"
    channel_wa = ChannelRow(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        name="WhatsApp Support",
        type=str(ChannelType.WHATSAPP),
        credentials={"phone_number_id": phone_id, "access_token": "tok", "verify_token": "v"},
        status="active",
    )

    respx.post(f"https://graph.facebook.com/v20.0/{phone_id}/messages").respond(
        status_code=200,
        json={"messaging_product": "whatsapp", "messages": [{"id": "wamid.DISPATCH1"}]},
    )

    msg_id = await dispatch_channel_message(
        channel=channel_wa,
        recipient="5511999998888",
        text="Mensagem via WhatsApp",
        last_inbound_at=NOW,
        now=NOW,
    )
    assert msg_id == "wamid.DISPATCH1"


@pytest.mark.asyncio
@respx.mock
async def test_zendesk_send_comment_autonomous_mode() -> None:
    creds = {
        "subdomain": "acme",
        "email": "agent@acme.com",
        "api_token": "zen-token",
    }

    route = respx.post("https://acme.zendesk.com/api/v2/tickets/35436/comments.json").respond(
        status_code=200,
        json={"comment": {"id": 8801, "body": "Olá!", "public": True}},
    )

    msg_id = await send_zendesk_comment(
        credentials=creds,
        ticket_id="35436",
        text="Olá!",
        mode=ChannelMode.AUTONOMOUS,
    )

    assert msg_id == "8801"
    assert route.called
    req = route.calls.last.request
    assert "Basic " in req.headers["Authorization"]
    body = req.read().decode()
    assert '"public":true' in body
    assert '"tags":["enxame_agent"]' in body


@pytest.mark.asyncio
@respx.mock
async def test_zendesk_send_comment_draft_internal_note_mode() -> None:
    creds = {
        "subdomain": "acme",
        "email": "agent@acme.com",
        "api_token": "zen-token",
    }

    route = respx.post("https://acme.zendesk.com/api/v2/tickets/35436/comments.json").respond(
        status_code=200,
        json={"comment": {"id": 8802, "body": "Nota interna de teste", "public": False}},
    )

    msg_id = await send_zendesk_comment(
        credentials=creds,
        ticket_id="35436",
        text="Nota interna de teste",
        mode=ChannelMode.DRAFT_INTERNAL_NOTE,
    )

    assert msg_id == "8802"
    assert route.called
    req = route.calls.last.request
    body = req.read().decode()
    assert '"public":false' in body
    assert '"tags":["enxame_agent"]' in body


@pytest.mark.asyncio
@respx.mock
async def test_zendesk_handles_error() -> None:
    creds = {
        "subdomain": "acme",
        "email": "agent@acme.com",
        "api_token": "wrong-token",
    }

    respx.post("https://acme.zendesk.com/api/v2/tickets/35436/comments.json").respond(
        status_code=401,
        json={"error": "Couldn't authenticate you"},
    )

    with pytest.raises(ChannelDeliveryError) as exc_info:
        await send_zendesk_comment(
            credentials=creds,
            ticket_id="35436",
            text="Oi",
        )
    assert "Zendesk delivery failed" in str(exc_info.value)


@pytest.mark.asyncio
@respx.mock
async def test_intercom_reply_autonomous_mode() -> None:
    creds = {"access_token": "intercom-token-123"}

    route = respx.post("https://api.intercom.io/conversations/conv_999/reply").respond(
        status_code=200,
        json={"id": "part_555", "type": "conversation"},
    )

    msg_id = await send_intercom_reply(
        credentials=creds,
        conversation_id="conv_999",
        text="Resposta pública no Intercom",
        mode=ChannelMode.AUTONOMOUS,
    )

    assert msg_id == "part_555"
    assert route.called
    req = route.calls.last.request
    assert req.headers["Authorization"] == "Bearer intercom-token-123"
    assert req.headers["Intercom-Version"] == "2.16"
    body = req.read().decode()
    assert '"message_type":"comment"' in body
    assert '"type":"admin"' in body


@pytest.mark.asyncio
@respx.mock
async def test_intercom_reply_draft_internal_note_mode() -> None:
    creds = {"access_token": "intercom-token-123"}

    route = respx.post("https://api.intercom.io/conversations/conv_999/reply").respond(
        status_code=200,
        json={"id": "part_556", "type": "conversation"},
    )

    msg_id = await send_intercom_reply(
        credentials=creds,
        conversation_id="conv_999",
        text="Nota interna no Intercom",
        mode=ChannelMode.DRAFT_INTERNAL_NOTE,
    )

    assert msg_id == "part_556"
    assert route.called
    req = route.calls.last.request
    body = req.read().decode()
    assert '"message_type":"note"' in body


@pytest.mark.asyncio
@respx.mock
async def test_dispatch_channel_message_routes_zendesk_and_intercom() -> None:
    channel_zen = ChannelRow(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        name="Zendesk Channel",
        type=str(ChannelType.ZENDESK),
        mode=str(ChannelMode.DRAFT_INTERNAL_NOTE),
        credentials={"subdomain": "acme", "email": "a@a.com", "api_token": "t"},
        status="active",
    )
    respx.post("https://acme.zendesk.com/api/v2/tickets/100/comments.json").respond(
        status_code=200,
        json={"comment": {"id": 1001}},
    )
    zen_id = await dispatch_channel_message(
        channel=channel_zen,
        recipient="100",
        text="Rascunho",
    )
    assert zen_id == "1001"

    channel_intercom = ChannelRow(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        name="Intercom Channel",
        type=str(ChannelType.INTERCOM),
        mode=str(ChannelMode.AUTONOMOUS),
        credentials={"access_token": "tok"},
        status="active",
    )
    respx.post("https://api.intercom.io/conversations/200/reply").respond(
        status_code=200,
        json={"id": "reply_2001"},
    )
    intercom_id = await dispatch_channel_message(
        channel=channel_intercom,
        recipient="200",
        text="Resposta pública",
    )
    assert intercom_id == "reply_2001"


@pytest.mark.asyncio
async def test_dispatch_channel_message_sandbox_bypasses_http() -> None:
    """When a channel is in sandbox mode, no HTTP calls are made and a sandbox ID is returned."""
    channel_sandbox = ChannelRow(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        name="Sandbox WhatsApp",
        type=str(ChannelType.WHATSAPP),
        mode=str(ChannelMode.AUTONOMOUS),
        credentials={},
        status="active",
        is_sandbox=True,
    )

    msg_id = await dispatch_channel_message(
        channel=channel_sandbox,
        recipient="5511999998888",
        text="Mensagem em modo sandbox",
    )

    assert msg_id.startswith("sandbox_")


@pytest.mark.asyncio
async def test_dispatch_channel_egress_sandbox() -> None:
    """dispatch_channel_egress records outbound turn and emits event without HTTP calls."""
    session = FakePipelineSession()
    ws_id = uuid.uuid4()
    channel = ChannelRow(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        name="Sandbox Channel",
        type=str(ChannelType.WHATSAPP),
        mode=str(ChannelMode.AUTONOMOUS),
        credentials={},
        status="active",
        is_sandbox=True,
    )
    thread = ThreadRow(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        channel_id=channel.id,
        external_contact_id="contact-123",
        status="open",
        created_at=NOW,
    )
    session.channels[channel.id] = channel
    session.threads[thread.id] = thread

    bus = FakePipelineBus()
    outbound = await dispatch_channel_egress(
        session=session,  # type: ignore[arg-type]
        channel=channel,
        thread=thread,
        text="Mensagem via egress sandbox",
        bus=bus,
    )

    assert outbound.external_message_id.startswith("sandbox_")
    assert outbound.content == "Mensagem via egress sandbox"
    assert outbound.direction == "outbound"
    assert outbound.role == "assistant"
    assert outbound.id in session.messages

    # Verify event emitted
    assert len(bus.thread_events) == 1
    event_ws, event = bus.thread_events[0]
    assert event_ws == str(ws_id)
    if isinstance(event, dict):
        assert event["type"] == "message_created"
        assert event["metadata"]["is_sandbox"] is True
        assert event["message_id"] == str(outbound.id)
    else:
        assert event.type == "message_created"
        assert event.metadata["is_sandbox"] is True
        assert event.message_id == str(outbound.id)


