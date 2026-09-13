"""Tests for external messaging egress adapters (WhatsApp Cloud API & Telegram Bot API)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from enxame.db.models import ChannelRow
from enxame.domain.models import ChannelType
from enxame.services.channel_egress import (
    ChannelDeliveryError,
    WhatsAppWindowExpiredError,
    dispatch_channel_message,
    send_telegram_message,
    send_whatsapp_message,
)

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
