"""External messaging egress: sending outbound agent turns to channel providers.

WhatsApp Cloud API and Telegram Bot API delivery adapters. Each adapter encapsulates the
vendor's calling convention, payload envelope, authentication and quirks:
- WhatsApp Cloud API: Bearer token auth, 24-hour customer service window enforcement for
  free-form text, wamid extraction from the response.
- Telegram Bot API: bot token in the URL path, markdown parsing with automatic plain-text
  fallback if Telegram's entity parser rejects malformed markdown formatting.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog

from enxame.db.models import ChannelRow
from enxame.domain.models import Channel, ChannelType

logger = structlog.get_logger(__name__)

WHATSAPP_WINDOW_DURATION = timedelta(hours=24)
DEFAULT_HTTP_TIMEOUT = 15.0


class ChannelDeliveryError(Exception):
    """Raised when an external channel provider rejects or fails to deliver an outbound message."""


class WhatsAppWindowExpiredError(ChannelDeliveryError):
    """Raised when attempting to send a free-form message outside Meta's 24-hour window."""


def is_within_whatsapp_window(
    last_inbound_at: datetime | None, now: datetime | None = None
) -> bool:
    """Whether the customer interaction is within Meta's 24-hour customer service window."""
    if last_inbound_at is None:
        return True
    current = now or datetime.now(UTC)
    return (current - last_inbound_at) <= WHATSAPP_WINDOW_DURATION


async def send_whatsapp_message(
    *,
    credentials: dict[str, Any],
    recipient: str,
    text: str,
    last_inbound_at: datetime | None = None,
    now: datetime | None = None,
    client: httpx.AsyncClient | None = None,
    api_url: str | None = None,
) -> str:
    """Dispatch a text message to a WhatsApp user via Meta's WhatsApp Cloud API.

    Enforces the 24-hour customer service window: Meta refuses free-form text outside 24h
    of the customer's last inbound message, so checking it here saves an unauthenticated
    or refused network round-trip and reports the refusal honestly.
    """
    if not is_within_whatsapp_window(last_inbound_at, now):
        current = now or datetime.now(UTC)
        logger.warning(
            "whatsapp_egress.window_expired",
            recipient=recipient,
            last_inbound_at=str(last_inbound_at),
        )
        raise WhatsAppWindowExpiredError(
            f"cannot send free-form WhatsApp message: the 24-hour window expired "
            f"at {last_inbound_at + WHATSAPP_WINDOW_DURATION if last_inbound_at else 'unknown'} "
            f"(current time {current})"
        )

    phone_number_id = credentials.get("phone_number_id")
    access_token = credentials.get("access_token")
    if not phone_number_id or not access_token:
        raise ChannelDeliveryError("WhatsApp credentials missing phone_number_id or access_token")

    base = api_url or f"https://graph.facebook.com/v20.0/{phone_number_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": recipient,
        "type": "text",
        "text": {"preview_url": False, "body": text},
    }
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    async def _send(c: httpx.AsyncClient) -> str:
        try:
            response = await c.post(base, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            logger.error("whatsapp_egress.network_error", recipient=recipient, error=str(exc))
            raise ChannelDeliveryError(f"WhatsApp network failure: {exc}") from exc

        if response.status_code >= 400:
            logger.error(
                "whatsapp_egress.rejected",
                status_code=response.status_code,
                body=response.text,
            )
            raise ChannelDeliveryError(
                f"WhatsApp delivery failed (status {response.status_code}): {response.text}"
            )

        data = response.json()
        messages = data.get("messages") or []
        msg_id = messages[0].get("id", "") if messages else ""
        logger.info("whatsapp_egress.sent", recipient=recipient, message_id=msg_id)
        return str(msg_id)

    if client is not None:
        return await _send(client)
    async with httpx.AsyncClient(timeout=DEFAULT_HTTP_TIMEOUT) as local_client:
        return await _send(local_client)


async def send_telegram_message(
    *,
    credentials: dict[str, Any],
    chat_id: str,
    text: str,
    client: httpx.AsyncClient | None = None,
    api_url: str | None = None,
) -> str:
    """Dispatch a text message to a Telegram chat using Telegram Bot API's ``sendMessage``.

    Attempts to deliver with ``parse_mode="Markdown"``. If Telegram returns 400 with an
    entity parse error (e.g. unclosed asterisk or underscore in model-generated markdown),
    automatically retries sending the plain text without ``parse_mode`` so the contact
    never loses a message due to markup formatting errors.
    """
    bot_token = credentials.get("bot_token")
    if not bot_token:
        raise ChannelDeliveryError("Telegram credentials missing bot_token")

    base = api_url or f"https://api.telegram.org/bot{bot_token}/sendMessage"

    async def _send(c: httpx.AsyncClient) -> str:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "Markdown",
        }
        try:
            response = await c.post(base, json=payload)
        except httpx.HTTPError as exc:
            logger.error("telegram_egress.network_error", chat_id=chat_id, error=str(exc))
            raise ChannelDeliveryError(f"Telegram network failure: {exc}") from exc

        if response.status_code == 400 and "can't parse entities" in response.text.lower():
            # Markdown parsing failed on Telegram side. Fall back to plain text.
            logger.info("telegram_egress.fallback_plain_text", chat_id=chat_id)
            payload.pop("parse_mode", None)
            try:
                response = await c.post(base, json=payload)
            except httpx.HTTPError as exc:
                raise ChannelDeliveryError(f"Telegram network failure on retry: {exc}") from exc

        if response.status_code >= 400:
            logger.error(
                "telegram_egress.rejected",
                status_code=response.status_code,
                body=response.text,
            )
            raise ChannelDeliveryError(
                f"Telegram delivery failed (status {response.status_code}): {response.text}"
            )

        data = response.json()
        result = data.get("result") or {}
        msg_id = str(result.get("message_id", ""))
        logger.info("telegram_egress.sent", chat_id=chat_id, message_id=msg_id)
        return msg_id

    if client is not None:
        return await _send(client)
    async with httpx.AsyncClient(timeout=DEFAULT_HTTP_TIMEOUT) as local_client:
        return await _send(local_client)


async def dispatch_channel_message(
    *,
    channel: ChannelRow | Channel,
    recipient: str,
    text: str,
    last_inbound_at: datetime | None = None,
    now: datetime | None = None,
    client: httpx.AsyncClient | None = None,
) -> str:
    """Route outbound delivery to the appropriate adapter based on channel type."""
    channel_type = ChannelType(channel.type)
    credentials = channel.credentials or {}

    if channel_type is ChannelType.WHATSAPP:
        return await send_whatsapp_message(
            credentials=credentials,
            recipient=recipient,
            text=text,
            last_inbound_at=last_inbound_at,
            now=now,
            client=client,
        )
    if channel_type is ChannelType.TELEGRAM:
        return await send_telegram_message(
            credentials=credentials,
            chat_id=recipient,
            text=text,
            client=client,
        )
    raise ChannelDeliveryError(f"egress not implemented for channel type {channel_type.value}")
