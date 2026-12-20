"""External messaging egress: sending outbound agent turns to channel providers.

WhatsApp Cloud API, Telegram Bot API, Zendesk Support API, and Intercom API adapters:
- WhatsApp Cloud API: Bearer token auth, 24-hour customer service window enforcement for
  free-form text, wamid extraction from the response.
- Telegram Bot API: bot token in the URL path, markdown parsing with automatic plain-text
  fallback if Telegram's entity parser rejects malformed markdown formatting.
- Zendesk Support API: HTTP Basic Auth with API token, support for ``draft_internal_note``
  (``public: False``) and ``autonomous`` (``public: True``), and ``enxame_agent`` tag tracking.
- Intercom API v2.16: Bearer token auth, alternating between ``message_type: "note"``
  (internal note) and ``message_type: "comment"`` (public response).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx
import structlog

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.redis_bus import publish_workspace_thread_event
from enxame.db.models import ChannelRow, ThreadMessageRow, ThreadRow
from enxame.db.repositories import ThreadRepository
from enxame.domain.events import ThreadEvent, ThreadEventType
from enxame.domain.models import (
    Channel,
    ChannelMode,
    ChannelType,
    MessageDirection,
    MessageRole,
    Thread,
)
from enxame.security.crypto import decrypt_dict

logger = structlog.get_logger(__name__)

WHATSAPP_WINDOW_DURATION = timedelta(hours=24)
DEFAULT_HTTP_TIMEOUT = 15.0


class ChannelDeliveryError(Exception):
    """Raised when an external channel provider rejects or fails to deliver an outbound message."""


class WhatsAppWindowExpiredError(ChannelDeliveryError):
    """Raised when attempting to send a free-form message outside Meta's 24-hour window."""


async def _with_client(
    client: httpx.AsyncClient | None,
    fn: Callable[[httpx.AsyncClient], Awaitable[str]],
) -> str:
    """Execute an HTTP operation using an injected or newly created client."""
    if client is not None:
        return await fn(client)
    async with httpx.AsyncClient(timeout=DEFAULT_HTTP_TIMEOUT) as local:
        return await fn(local)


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

    return await _with_client(client, _send)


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

    return await _with_client(client, _send)


async def send_zendesk_comment(
    *,
    credentials: dict[str, Any],
    ticket_id: str,
    text: str,
    mode: ChannelMode = ChannelMode.AUTONOMOUS,
    client: httpx.AsyncClient | None = None,
    api_url: str | None = None,
) -> str:
    """Dispatch a comment to a Zendesk ticket via Zendesk Support API.

    Supports pilot mode (``draft_internal_note`` -> ``public: False``) and autonomous mode
    (``public: True``). Marks tickets with ``enxame_agent`` tag to prevent auto-reply loops
    on webhooks triggered by the agent's own turns.
    """
    subdomain = credentials.get("subdomain")
    email = credentials.get("email")
    api_token = credentials.get("api_token")
    if not subdomain or not email or not api_token:
        raise ChannelDeliveryError("Zendesk credentials missing subdomain, email, or api_token")

    base = api_url or f"https://{subdomain}.zendesk.com/api/v2/tickets/{ticket_id}/comments.json"
    is_public = mode == ChannelMode.AUTONOMOUS
    payload = {
        "ticket": {
            "comment": {
                "body": text,
                "public": is_public,
            },
            "additional_tags": ["enxame_agent"],
        },
        "comment": {
            "body": text,
            "public": is_public,
        },
        "additional_tags": ["enxame_agent"],
        "tags": ["enxame_agent"],
    }

    async def _send(c: httpx.AsyncClient) -> str:
        try:
            response = await c.post(
                base,
                json=payload,
                auth=(f"{email}/token", api_token),
            )
        except httpx.HTTPError as exc:
            logger.error("zendesk_egress.network_error", ticket_id=ticket_id, error=str(exc))
            raise ChannelDeliveryError(f"Zendesk network failure: {exc}") from exc

        if response.status_code >= 400:
            logger.error(
                "zendesk_egress.rejected",
                status_code=response.status_code,
                body=response.text,
            )
            raise ChannelDeliveryError(
                f"Zendesk delivery failed (status {response.status_code}): {response.text}"
            )

        data = response.json()
        comment = data.get("comment") or (data.get("ticket") or {}).get("comment") or {}
        msg_id = str(comment.get("id") or data.get("id") or "")
        logger.info(
            "zendesk_egress.sent",
            ticket_id=ticket_id,
            comment_id=msg_id,
            public=is_public,
        )
        return msg_id

    return await _with_client(client, _send)


async def send_intercom_reply(
    *,
    credentials: dict[str, Any],
    conversation_id: str,
    text: str,
    mode: ChannelMode = ChannelMode.AUTONOMOUS,
    client: httpx.AsyncClient | None = None,
    api_url: str | None = None,
) -> str:
    """Dispatch a reply to an Intercom conversation via Intercom API v2.16.

    Switches message type between ``note`` (internal note for pilot mode) and ``comment``
    (public response for autonomous mode).
    """
    access_token = credentials.get("access_token")
    if not access_token:
        raise ChannelDeliveryError("Intercom credentials missing access_token")

    base = api_url or f"https://api.intercom.io/conversations/{conversation_id}/reply"
    message_type = "note" if mode == ChannelMode.DRAFT_INTERNAL_NOTE else "comment"
    admin_id = credentials.get("admin_id")
    payload = {
        "message_type": message_type,
        "type": "admin",
        "body": text,
    }
    if admin_id:
        payload["admin_id"] = str(admin_id)
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Intercom-Version": "2.16",
        "Content-Type": "application/json",
    }

    async def _send(c: httpx.AsyncClient) -> str:
        try:
            response = await c.post(base, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            logger.error(
                "intercom_egress.network_error",
                conversation_id=conversation_id,
                error=str(exc),
            )
            raise ChannelDeliveryError(f"Intercom network failure: {exc}") from exc

        if response.status_code >= 400:
            logger.error(
                "intercom_egress.rejected",
                status_code=response.status_code,
                body=response.text,
            )
            raise ChannelDeliveryError(
                f"Intercom delivery failed (status {response.status_code}): {response.text}"
            )

        data = response.json()
        parts = (data.get("conversation_parts") or {}).get("conversation_parts") or []
        msg_id = str((parts[0] if parts else {}).get("id") or data.get("id") or "")
        logger.info(
            "intercom_egress.sent",
            conversation_id=conversation_id,
            message_id=msg_id,
            type=message_type,
        )
        return msg_id

    return await _with_client(client, _send)


async def dispatch_channel_message(
    *,
    channel: ChannelRow | Channel,
    recipient: str,
    text: str,
    last_inbound_at: datetime | None = None,
    now: datetime | None = None,
    mode: ChannelMode | None = None,
    client: httpx.AsyncClient | None = None,
) -> str:
    """Route outbound delivery to the appropriate adapter based on channel type.

    If channel is in sandbox mode, bypass external HTTP calls and return a synthetic sandbox ID.
    """
    if getattr(channel, "is_sandbox", False):
        logger.info(
            "channel_egress.sandbox_bypassed",
            channel_id=str(getattr(channel, "id", "unknown")),
            channel_type=str(getattr(channel, "type", "unknown")),
            recipient=recipient,
        )
        return f"sandbox_{uuid.uuid4()}"

    channel_type = ChannelType(channel.type)
    credentials = decrypt_dict(channel.credentials or {})
    mode_val: ChannelMode
    if mode is not None:
        mode_val = mode
    elif hasattr(channel, "mode") and channel.mode:
        mode_val = ChannelMode(channel.mode) if isinstance(channel.mode, str) else channel.mode
    else:
        mode_val = ChannelMode.AUTONOMOUS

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
    if channel_type is ChannelType.ZENDESK:
        return await send_zendesk_comment(
            credentials=credentials,
            ticket_id=recipient,
            text=text,
            mode=mode_val,
            client=client,
        )
    if channel_type is ChannelType.INTERCOM:
        return await send_intercom_reply(
            credentials=credentials,
            conversation_id=recipient,
            text=text,
            mode=mode_val,
            client=client,
        )
    raise ChannelDeliveryError(f"egress not implemented for channel type {channel_type.value}")


async def dispatch_channel_egress(
    *,
    session: AsyncSession,
    channel: ChannelRow | Channel,
    thread: ThreadRow | Thread,
    text: str,
    direction: MessageDirection | str = MessageDirection.OUTBOUND,
    role: MessageRole | str = MessageRole.ASSISTANT,
    run_id: uuid.UUID | None = None,
    media_urls: list[str] | None = None,
    last_inbound_at: datetime | None = None,
    now: datetime | None = None,
    client: httpx.AsyncClient | None = None,
    bus: Any | None = None,
) -> ThreadMessageRow:
    """Dispatch an outbound turn to a channel and persist the message.

    If channel is in sandbox mode, external vendor HTTP APIs are bypassed and a synthetic
    sandbox message ID is generated. The message is persisted in thread_messages and a
    pub/sub event is published to the workspace threads channel in Redis.
    """
    is_sandbox = bool(getattr(channel, "is_sandbox", False))

    recipient_id = thread.external_contact_id
    channel_type = getattr(channel, "type", "")
    if str(channel_type) == str(ChannelType.INTERCOM):
        recipient_id = (getattr(thread, "contact_metadata", None) or {}).get(
            "conversation_id"
        ) or recipient_id

    # 1. Record outbound turn in database
    thread_repo = ThreadRepository(session)
    temp_external_id = f"sandbox_{uuid.uuid4()}" if is_sandbox else str(uuid.uuid4())
    outbound_msg, _ = await thread_repo.add_message(
        thread_id=thread.id,
        workspace_id=channel.workspace_id,
        channel_id=channel.id,
        direction=direction,
        external_message_id=temp_external_id,
        role=role,
        content=text,
        media_urls=media_urls,
        run_id=run_id,
    )
    await session.commit()

    # 2. Dispatch to external channel provider if not in sandbox mode
    if not is_sandbox:
        external_id = await dispatch_channel_message(
            channel=channel,
            recipient=recipient_id,
            text=text,
            last_inbound_at=last_inbound_at,
            now=now,
            client=client,
        )
        if external_id:
            outbound_msg.external_message_id = external_id
            await session.commit()

    # 3. Publish thread event to Redis
    event = ThreadEvent(
        type=ThreadEventType.MESSAGE_CREATED,
        workspace_id=str(channel.workspace_id),
        thread_id=str(thread.id),
        channel_id=str(channel.id),
        message_id=str(outbound_msg.id),
        direction=str(outbound_msg.direction),
        role=str(outbound_msg.role),
        content=text,
        content_snippet=text[:100],
        media_urls=media_urls or [],
        status=getattr(thread, "status", "open"),
        assigned_to=getattr(thread, "assigned_to", "agent"),
        metadata={"is_sandbox": is_sandbox},
        created_at=(
            outbound_msg.created_at.isoformat()
            if getattr(outbound_msg, "created_at", None)
            else datetime.now(UTC).isoformat()
        ),
    )
    await publish_workspace_thread_event(channel.workspace_id, event, bus=bus)
    return outbound_msg
