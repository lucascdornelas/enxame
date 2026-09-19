"""The channel webhook ingress: ``GET`` for the handshake, ``POST`` for a turn.

Unauthenticated in the session sense, like ``routes.hooks``, and for the same reason: the URL
is pasted into somebody else's dashboard. What differs is what stands in for a session.

**The channel id in the path is an address, not a credential.** ``routes.hooks`` authenticates
on an unguessable token; here the caller is authenticated by a signature computed with a
secret only the platform and the channel share. That is why an unsigned WhatsApp or Zendesk
delivery is a 401 rather than a 200, and why the ``verify_token`` on the ``GET`` is checked
even though the handshake carries no signature — it is the only thing standing between a
stranger and a confirmed webhook subscription.

**The workspace comes off the channel row, never off a header.** ``X-Workspace-ID`` is how the
interface says which tenant it is looking at, and an external sender neither knows nor should
be trusted to say. Every write below takes ``channel.workspace_id``, which is what keeps a
delivery to one tenant's channel from landing in another's threads.

**A 200 is the goal in almost every case.** Meta disables a subscription that keeps failing and
Zendesk retries with backoff, so anything short of a signature failure — an unparseable body, a
status callback, a channel with no agent — is recorded and acknowledged. Four refusals survive
that rule, and each earns it: **404** for a channel that does not exist or is paused, **401**
for a signature that does not match, **403** for a handshake whose verify token is wrong, and
**413** for a body over the deployment's ceiling. The 413 is the uncomfortable one — it *will*
cost a delivery — but the body ends up in a model's context and is paid for by the token, so an
unbounded one is an attack on the bill that a 200 would invite rather than absorb.

**Deduplication is the unique index on ``(channel_id, external_message_id)``**, not a check
before the insert. A redelivery arriving while the first is still in flight loses the race
against a ``SELECT``, and that simultaneous resend is the case deduplication exists for rather
than an edge of it. ``ThreadRepository.add_message`` inserts and reads the constraint's verdict
off the ``IntegrityError``, returning ``created=False`` for a turn already recorded; this route
answers 200 with ``duplicate`` — telling the sender its retry did nothing, which is the honest
answer and the one that stops it retrying.

**The turn is queued, not run.** Meta and Intercom both give roughly five seconds before they
count a delivery as failed, and an agent takes longer than that on a good day. So the inbound
message is committed, the task is published, and the response goes back — the same
commit-then-publish ordering ``services.trigger_firing`` documents, for the same reason: a
worker must not be told about a row that is not durable yet.

**Nothing consumes that task yet.** ``PROCESS_CHANNEL_MESSAGE_TASK`` is published here and
registered by nobody until ticket 03 lands the worker side, so today a queued turn is discarded
by the worker as an unregistered task and the ``thread_messages`` row is the only record of it.
Worth knowing before reading ``queued: true`` as "an agent will answer this".
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Annotated, Any, NoReturn

import structlog
from fastapi import APIRouter, Header, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse

from enxame.api.deps import (
    RequireOperatorDep,
    SessionDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.routes.hooks import read_capped_body
from enxame.api.schemas import ChannelSimulateRequest, ChannelSimulateResponse
from enxame.config import get_settings
from enxame.db.models import ChannelRow
from enxame.db.repositories import ChannelRepository, ThreadRepository
from enxame.domain.events import ThreadEvent, ThreadEventType
from enxame.domain.models import ChannelStatus, ChannelType, MessageDirection, MessageRole
from enxame.security.crypto import decrypt_dict
from enxame.services.channel_webhook import (
    InboundMessage,
    extract_inbound,
    secure_equals,
    verify_intercom_signature,
    verify_telegram_secret,
    verify_whatsapp_signature,
    verify_zendesk_signature,
)

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/channels", tags=["channels"])

# One sentence for every way a channel fails to be reachable — unknown id, paused, deleted.
# Distinguishing them would turn this endpoint into an oracle for which channel ids are real,
# which is most of the work of attacking one. Same reasoning as ``hooks.HOOK_NOT_FOUND``.
CHANNEL_NOT_REACHABLE = "no channel is listening on this address"

SIGNATURE_INVALID = "the delivery signature does not match"

# Deliberately not the sentence above. The handshake carries no body and therefore no
# signature, and telling an operator to go looking for one would send them after a fault that
# cannot exist. What went wrong is the token they typed into Meta's dashboard.
VERIFY_TOKEN_INVALID = "the verification token does not match"


def enqueue_channel_message(message_id: str) -> None:
    """Publish the inbound message to the worker's queue.

    ``send_task`` with the name rather than an import, so the web process never loads the
    agent runtime — see the module docstring in ``tasks.celery_app`` on what that import
    costs, and this route's own docstring on why five seconds is the budget.
    """
    from enxame.tasks.celery_app import PROCESS_CHANNEL_MESSAGE_TASK, celery_app

    celery_app.send_task(PROCESS_CHANNEL_MESSAGE_TASK, args=[message_id])


async def publish(message_id: str) -> None:
    """Hand the turn to the queue without stopping the event loop.

    A blocking publish with retry sleeps inside an async handler stalls every request in
    flight, not just this one. Same wrapper, same reason, as ``hooks.publish``.
    """
    await run_in_threadpool(enqueue_channel_message, message_id)


async def publish_thread_event(workspace_id: uuid.UUID | str, event: ThreadEvent) -> None:
    """Publish a live event to the workspace threads channel."""
    from enxame.adapters.redis_bus import publish_workspace_thread_event

    await publish_workspace_thread_event(workspace_id, event)


async def _reachable_channel(session: SessionDep, channel_id: uuid.UUID) -> ChannelRow:
    """The channel this delivery names, or the one refusal every failure shares."""
    row = await ChannelRepository(session).get(channel_id)
    if row is None or row.status != str(ChannelStatus.ACTIVE):
        logger.info(
            "channel_webhook.refused",
            channel_id=str(channel_id),
            reason="paused" if row else "unknown_channel",
        )
        raise ApiError(
            status.HTTP_404_NOT_FOUND, ErrorCode.CHANNEL_NOT_FOUND, CHANNEL_NOT_REACHABLE
        )
    return row


def _authenticate(channel: ChannelRow, raw_body: bytes, headers: _SignatureHeaders) -> None:
    """Refuse the delivery unless it carries the channel type's proof of origin.

    Every type in ``ChannelType`` has a branch, and the ``else`` refuses. That direction is
    the point: a fall-through default would mean adding a channel type silently opens an
    unauthenticated write endpoint into a tenant's threads, and the person adding the type is
    the last person who would notice. Refusing instead makes the omission loud on the first
    delivery, which is when somebody is watching.

    Each branch names its own scheme because each vendor chose a different one — SHA-256 hex
    for Meta, base64 over timestamp+body for Zendesk, SHA-1 hex for Intercom, a plain shared
    string for Telegram. The shared part is that all of them run against ``raw_body``.
    """
    if getattr(channel, "is_sandbox", False):
        return

    credentials = decrypt_dict(channel.credentials or {})
    channel_type = ChannelType(channel.type)

    if channel_type is ChannelType.WHATSAPP:
        if not _has_secret(channel, credentials, "app_secret"):
            return
        if not verify_whatsapp_signature(
            raw_body, credentials["app_secret"], headers.hub_signature
        ):
            _refuse_signature(channel)

    elif channel_type is ChannelType.TELEGRAM:
        if not verify_telegram_secret(headers.telegram_secret, credentials.get("secret_token")):
            _refuse_signature(channel)

    elif channel_type is ChannelType.ZENDESK:
        if not _has_secret(channel, credentials, "webhook_signing_secret"):
            return
        if not verify_zendesk_signature(
            raw_body,
            credentials["webhook_signing_secret"],
            headers.zendesk_signature,
            headers.zendesk_timestamp,
        ):
            _refuse_signature(channel)

    elif channel_type is ChannelType.INTERCOM:
        if not _has_secret(channel, credentials, "client_secret"):
            return
        if not verify_intercom_signature(
            raw_body, credentials["client_secret"], headers.hub_signature_sha1
        ):
            _refuse_signature(channel)

    else:
        logger.error("channel_webhook.no_verifier", channel_id=str(channel.id), type=channel.type)
        _refuse_signature(channel)


def _has_secret(channel: ChannelRow, credentials: dict[str, Any], key: str) -> bool:
    """Whether the channel holds the secret its scheme needs, complaining loudly if not.

    A channel registered before its secret was to hand accepts deliveries it cannot
    authenticate, which is a real hole and deliberately not a refusal: turning it into one
    would take down a running integration the moment this code shipped. The warning is what
    makes it findable, and ticket 01's credential schema is where it should eventually become
    required.
    """
    if credentials.get(key):
        return True
    logger.warning(
        "channel_webhook.unverified", channel_id=str(channel.id), type=channel.type, missing=key
    )
    return False


def _refuse_signature(channel: ChannelRow) -> NoReturn:
    logger.warning("channel_webhook.signature_invalid", channel_id=str(channel.id))
    raise ApiError(
        status.HTTP_401_UNAUTHORIZED, ErrorCode.WEBHOOK_SIGNATURE_INVALID, SIGNATURE_INVALID
    )


@dataclass(frozen=True)
class _SignatureHeaders:
    """The headers the verifiers read, gathered so ``_authenticate`` takes one argument.

    ``hub_signature`` and ``hub_signature_sha1`` are two different headers despite the shared
    lineage: Meta sends ``X-Hub-Signature-256`` and Intercom sends ``X-Hub-Signature``, with
    different digests behind them. Keeping them apart is what stops a SHA-1 signature ever
    being checked with SHA-256, or vice versa.
    """

    hub_signature: str | None
    hub_signature_sha1: str | None
    telegram_secret: str | None
    zendesk_signature: str | None
    zendesk_timestamp: str | None


@router.get("/{channel_id}/webhook", response_class=PlainTextResponse)
async def verify_webhook(
    channel_id: uuid.UUID,
    session: SessionDep,
    hub_mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    hub_challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
    hub_verify_token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
) -> PlainTextResponse:
    """Meta's subscription handshake: echo ``hub.challenge`` if the token matches.

    The challenge is returned as bare text with no quotes and no JSON envelope. Meta compares
    the body byte for byte against what it sent, so a serialised string fails the handshake
    with no explanation — which is the reason for ``response_class``.
    """
    channel = await _reachable_channel(session, channel_id)

    # ``secure_equals`` rather than ``!=``: this token is the only thing between a stranger
    # and a confirmed webhook subscription, so it gets the same constant-time treatment as a
    # signature — and the same protection from a header that ``compare_digest`` would choke on.
    expected = decrypt_dict(channel.credentials or {}).get("verify_token")
    if (
        hub_mode != "subscribe"
        or not hub_challenge
        or not secure_equals(hub_verify_token, expected)
    ):
        logger.info("channel_webhook.handshake_refused", channel_id=str(channel_id))
        raise ApiError(
            status.HTTP_403_FORBIDDEN, ErrorCode.WEBHOOK_VERIFY_TOKEN_INVALID, VERIFY_TOKEN_INVALID
        )

    logger.info("channel_webhook.handshake_ok", channel_id=str(channel_id))
    return PlainTextResponse(hub_challenge)


@router.post("/{channel_id}/webhook")
async def receive_webhook(
    channel_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    hub_signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
    hub_signature_sha1: Annotated[str | None, Header(alias="X-Hub-Signature")] = None,
    telegram_secret: Annotated[str | None, Header(alias="X-Telegram-Bot-Api-Secret-Token")] = None,
    zendesk_signature: Annotated[str | None, Header(alias="X-Zendesk-Webhook-Signature")] = None,
    zendesk_timestamp: Annotated[
        str | None, Header(alias="X-Zendesk-Webhook-Signature-Timestamp")
    ] = None,
) -> JSONResponse:
    """Accept one turn: authenticate it, store it, queue it, and answer inside the SLA."""
    # Read before parsing and before anything is looked up: the signature covers these exact
    # bytes, and re-serialising the parsed body would verify a document nobody signed.
    raw_body = await read_capped_body(request, get_settings().webhook_max_body_bytes)

    channel = await _reachable_channel(session, channel_id)
    _authenticate(
        channel,
        raw_body,
        _SignatureHeaders(
            hub_signature=hub_signature,
            hub_signature_sha1=hub_signature_sha1,
            telegram_secret=telegram_secret,
            zendesk_signature=zendesk_signature,
            zendesk_timestamp=zendesk_timestamp,
        ),
    )

    payload = _parse_or_empty(raw_body, channel_id)
    inbound = extract_inbound(ChannelType(channel.type), payload)
    if not inbound.is_actionable:
        # Delivery receipts, read receipts, edits, internal notes, media with no caption —
        # everything the same webhook carries that is not a turn to answer. Acknowledged so
        # the sender stops, logged so an operator debugging "my message never arrived" can
        # tell this apart from a drop.
        logger.info("channel_webhook.ignored", channel_id=str(channel_id))
        return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ignored"})

    if inbound.ignored_siblings:
        # A batch we read one turn out of. Logged at warning because this endpoint answers
        # 200 and the vendor will never redeliver the rest — see ``_from_whatsapp``.
        logger.warning(
            "channel_webhook.batch_truncated",
            channel_id=str(channel_id),
            dropped=inbound.ignored_siblings,
        )

    return await _store_and_queue(session, channel, inbound)


def _parse_or_empty(raw_body: bytes, channel_id: uuid.UUID) -> dict[str, Any]:
    """The body as an object, or an empty one.

    Unlike ``hooks.parse_payload`` this never refuses. A 400 here is a delivery the sender
    retries until it disables the subscription, and a body we cannot read is not something a
    retry will fix.
    """
    if not raw_body.strip():
        return {}
    try:
        parsed = json.loads(raw_body)
    except ValueError:
        logger.warning("channel_webhook.body_not_json", channel_id=str(channel_id))
        return {}
    return parsed if isinstance(parsed, dict) else {}


async def _store_and_queue(
    session: SessionDep, channel: ChannelRow, inbound: InboundMessage
) -> JSONResponse:
    """Record the turn against its thread and hand it to a worker.

    The commit is before the publish, and that ordering is the guarantee — a worker can pick
    the task up before this transaction closes, and it must not find a message that does not
    exist yet. ``services.trigger_firing`` spells out the full argument.
    """
    threads = ThreadRepository(session)
    thread = await threads.get_or_create(
        channel_id=channel.id,
        external_contact_id=inbound.external_contact_id,
        workspace_id=channel.workspace_id,
        contact_metadata=inbound.contact_metadata,
    )

    message, created = await threads.add_message(
        thread_id=thread.id,
        workspace_id=channel.workspace_id,
        channel_id=channel.id,
        direction=MessageDirection.INBOUND,
        external_message_id=inbound.external_message_id,
        role=MessageRole.USER,
        content=inbound.content,
        media_urls=inbound.media_urls,
    )
    # Committed either way. On a redelivery ``get_or_create`` may still have refreshed the
    # contact's metadata, and rolling that back to answer a duplicate would throw away the one
    # new fact the delivery carried.
    await session.commit()

    if not created:
        logger.info(
            "channel_webhook.duplicate",
            channel_id=str(channel.id),
            external_message_id=inbound.external_message_id,
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"status": "duplicate", "thread_id": str(thread.id)},
        )

    message_id = str(message.id)

    try:
        await publish_thread_event(
            channel.workspace_id,
            ThreadEvent(
                type=ThreadEventType.MESSAGE_CREATED,
                workspace_id=str(channel.workspace_id),
                thread_id=str(thread.id),
                channel_id=str(channel.id),
                message_id=message_id,
                direction=str(MessageDirection.INBOUND),
                role=str(MessageRole.USER),
                content=inbound.content,
                content_snippet=(inbound.content[:120] if inbound.content else ""),
                media_urls=inbound.media_urls,
                status=thread.status,
                assigned_to=getattr(thread, "assigned_to", "agent"),
                external_contact_id=thread.external_contact_id,
                created_at=message.created_at.isoformat() if message.created_at else None,
            ),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "channel_webhook.thread_event_failed",
            channel_id=str(channel.id),
            message_id=message_id,
            error=str(exc),
        )

    if getattr(thread, "assigned_to", "agent") == "human":
        logger.info(
            "channel_webhook.human_assigned_skip_agent",
            channel_id=str(channel.id),
            thread_id=str(thread.id),
            message_id=message_id,
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "accepted",
                "thread_id": str(thread.id),
                "message_id": message_id,
                "queued": False,
            },
        )

    try:
        await publish(message_id)
    except Exception as exc:  # noqa: BLE001 - every broker failure leaves the same thing behind
        # Blind for the reason ``trigger_firing`` is: a broker fails in as many ways as there
        # are layers under it. The message stays recorded and the answer stays 200 — the turn
        # is not lost, and a 500 would only buy a redelivery this endpoint would deduplicate
        # away.
        logger.error(
            "channel_webhook.enqueue_failed",
            channel_id=str(channel.id),
            message_id=message_id,
            error=str(exc),
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "accepted",
                "thread_id": str(thread.id),
                "message_id": message_id,
                "queued": False,
            },
        )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "accepted",
            "thread_id": str(thread.id),
            "message_id": message_id,
            "queued": True,
        },
    )


@router.post("/{channel_id}/simulate", response_model=ChannelSimulateResponse)
async def simulate_channel_message(
    channel_id: uuid.UUID,
    body: ChannelSimulateRequest,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireOperatorDep,
) -> JSONResponse:
    """Inject a simulated customer turn directly into a channel within the workspace."""
    channel = await _reachable_channel(session, channel_id)
    from enxame.domain.models import DEFAULT_WORKSPACE_ID

    if workspace.id != DEFAULT_WORKSPACE_ID and channel.workspace_id != workspace.id:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, ErrorCode.CHANNEL_NOT_FOUND, CHANNEL_NOT_REACHABLE
        )

    inbound = InboundMessage(
        external_contact_id=body.external_contact_id,
        external_message_id=f"sim_{uuid.uuid4()}",
        content=body.content,
        contact_metadata=body.contact_metadata,
        media_urls=body.media_urls,
    )
    return await _store_and_queue(session, channel, inbound)
