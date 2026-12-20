"""Webhook ingress: signature verification and payload normalisation.

The one place where somebody else's HTTP request becomes an ``InboundMessage`` this
application recognises. Two jobs live here and nothing else does, because both are pure
functions of bytes and neither should need a database to be tested.

**Signatures are checked against the raw body, never the parsed one.** Re-serialising JSON
changes key order and whitespace, and a HMAC over the result verifies a document the sender
never signed. Every verifier below takes ``bytes``.

**Comparison is constant-time**, through ``secure_equals`` rather than ``compare_digest``
directly. A byte-at-a-time ``==`` leaks the position of the first mismatch through timing,
which is enough to forge a signature one byte at a time — but ``compare_digest`` *raises*
on a ``str`` holding a codepoint above U+007F, and Starlette decodes header bytes as
latin-1, so any high byte in a header would turn a 401 into a 500. Wrapping it is what makes
"reject the delivery" the answer to a hostile header rather than "crash the endpoint".

**Every channel type authenticates differently**, and pretending otherwise would mean the
weakest scheme setting the bar for all four. WhatsApp signs the body with the app secret;
Zendesk signs *timestamp + body*, so a captured delivery cannot be replayed under a new
timestamp; Intercom signs with SHA-1 rather than SHA-256, which is not our choice to make;
Telegram offers no signature at all, only a shared secret echoed in a header.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass, field, replace
from typing import Any

from enxame.domain.models import ChannelType


def secure_equals(left: str | None, right: str | None) -> bool:
    """Constant-time string comparison that answers ``False`` where it cannot compare.

    ``hmac.compare_digest`` refuses a ``str`` containing a codepoint above U+007F, and a
    header is whatever bytes the caller sent — so the encode below is what keeps a hostile
    ``X-Hub-Signature-256: caf\xe9`` a rejected delivery rather than an unhandled
    ``TypeError``. Encoding both sides to bytes also keeps the comparison constant-time,
    which a ``isascii()`` guard on its own would not.
    """
    if left is None or right is None:
        return False
    return hmac.compare_digest(
        left.encode("utf-8", "surrogateescape"), right.encode("utf-8", "surrogateescape")
    )


def verify_whatsapp_signature(raw_body: bytes, app_secret: str, header: str | None) -> bool:
    """Meta's ``X-Hub-Signature-256``: ``sha256=`` followed by a hex HMAC of the raw body."""
    prefix = "sha256="
    if not header or not header.startswith(prefix):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return secure_equals(expected, header[len(prefix) :])


def verify_zendesk_signature(
    raw_body: bytes, signing_secret: str, header: str | None, timestamp: str | None
) -> bool:
    """Zendesk's ``X-Zendesk-Webhook-Signature``: base64 HMAC over *timestamp + body*.

    The timestamp is inside the signed message, which is what makes a captured delivery
    un-replayable — an attacker cannot move it forward without invalidating the signature.
    """
    if not header or not timestamp:
        return False
    digest = hmac.new(
        signing_secret.encode(),
        timestamp.encode("utf-8", "surrogateescape") + raw_body,
        hashlib.sha256,
    )
    return secure_equals(base64.b64encode(digest.digest()).decode(), header)


def verify_intercom_signature(raw_body: bytes, client_secret: str, header: str | None) -> bool:
    """Intercom's ``X-Hub-Signature``: ``sha1=`` and a hex HMAC-**SHA1** of the raw body.

    SHA-1 and the unsuffixed header name are both Intercom's choice, not ours, and the near
    miss with Meta's ``X-Hub-Signature-256``/SHA-256 is exactly why this has its own function
    rather than a digest parameter on the WhatsApp one. A verifier that silently accepted the
    wrong algorithm would be worse than none, because it would look implemented.
    """
    prefix = "sha1="
    if not header or not header.startswith(prefix):
        return False
    expected = hmac.new(client_secret.encode(), raw_body, hashlib.sha1).hexdigest()
    return secure_equals(expected, header[len(prefix) :])


def verify_telegram_secret(header: str | None, expected: str | None) -> bool:
    """Telegram's ``X-Telegram-Bot-Api-Secret-Token``: a shared string, echoed back.

    A channel registered without a secret token has nothing to check, and this returns
    ``True`` — the alternative would be refusing every delivery to a channel that Telegram
    itself considers correctly configured. What protects that channel is the unguessable
    ``channel_id`` in the URL, which is weaker, and the reason ``secret_token`` is worth
    setting.
    """
    if not expected:
        return True
    return secure_equals(header, expected)


@dataclass(frozen=True)
class InboundMessage:
    """One turn from a contact, in the shape the thread layer stores.

    ``external_message_id`` is the deduplication key and therefore the only field that must
    be stable across redeliveries of the same turn — it is the sender's own id (``wamid``,
    ``update_id``, comment id), never one we mint here.

    ``ignored_siblings`` is how a batch that carried more than one turn admits it. See
    ``_from_whatsapp``: the count is logged rather than silently dropped, because a delivery
    answered with 200 is never retried, and silent loss under load is the failure nobody can
    diagnose afterwards.
    """

    external_contact_id: str
    external_message_id: str
    content: str
    contact_metadata: dict[str, Any] = field(default_factory=dict)
    media_urls: list[str] = field(default_factory=list)
    ignored_siblings: int = 0

    @property
    def is_actionable(self) -> bool:
        """Whether this delivery is a turn to answer rather than a status notification.

        Meta sends delivery receipts and read receipts down the same webhook as messages,
        and Telegram sends edits, joins and reactions. Those parse cleanly and identify
        nobody, so the first two tests are that we have a contact and a message id.

        Empty ``content`` with no media fails too, and that is the interesting case: a
        WhatsApp image or a Telegram voice note parses to a real contact and a real id but no
        text, and queuing it would run the agent against an empty prompt — a turn it cannot
        answer and a bill it still incurs. Until an extractor fills ``media_urls`` this is
        the honest refusal.
        """
        if not (self.external_contact_id and self.external_message_id):
            return False
        return bool(self.content.strip() or self.media_urls)


def _from_whatsapp(payload: dict[str, Any]) -> InboundMessage:
    """The first message in Meta's ``entry[].changes[].value`` envelope.

    Meta batches, and this reads one turn per delivery. That is a deliberate floor rather
    than an oversight: the batch only fills under load Meta itself rate-limits us into, and a
    partially-processed batch is harder to reason about than a counted one. What makes it
    survivable is that the count comes back in ``ignored_siblings`` and is logged — this
    endpoint answers 200, so Meta will never redeliver what we drop here.
    """
    first: InboundMessage | None = None
    total = 0
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            messages = value.get("messages") or []
            total += len(messages)
            if first is not None or not messages:
                continue
            message = messages[0]
            contacts = value.get("contacts") or []
            profile = (contacts[0].get("profile") or {}) if contacts else {}
            media_urls: list[str] = []
            if payload.get("media_urls"):
                media_urls.extend(list(payload["media_urls"]))
            for media_key in ("image", "audio", "document", "video", "voice"):
                item = message.get(media_key)
                if isinstance(item, dict):
                    url = item.get("url") or item.get("link")
                    if url:
                        media_urls.append(str(url))
            first = InboundMessage(
                external_contact_id=str(message.get("from") or ""),
                external_message_id=str(message.get("id") or ""),
                content=str((message.get("text") or {}).get("body") or ""),
                contact_metadata={"name": profile.get("name", "")} if profile else {},
                media_urls=media_urls,
            )
    if first is None:
        return InboundMessage("", "", "")
    return replace(first, ignored_siblings=max(total - 1, 0))


def _from_telegram(payload: dict[str, Any]) -> InboundMessage:
    """A Bot API ``Update``, keyed on ``update_id``.

    The chat id is the contact, not the user id: a group has many users and one thread.
    ``update_id`` is the deduplication key rather than ``message_id``, because Telegram
    guarantees it unique per bot while ``message_id`` is only unique per chat.
    """
    message = payload.get("message") or payload.get("edited_message") or {}
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    update_id = payload.get("update_id")
    return InboundMessage(
        external_contact_id=str(chat.get("id") or ""),
        external_message_id=str(update_id) if update_id is not None else "",
        content=str(message.get("text") or message.get("caption") or ""),
        contact_metadata={
            key: sender[key] for key in ("first_name", "last_name", "username") if sender.get(key)
        },
    )


def _from_zendesk(payload: dict[str, Any]) -> InboundMessage:
    """A Zendesk trigger notification, keyed on the comment.

    The fields are the ones the trigger template in the connector research writes:
    ``latest_comment`` carries the turn, and the top level carries the ticket. The older
    flat ``comment_id``/``comment_body`` spelling is accepted as a fallback so a workspace
    with a hand-written template does not go silent — silence is what a wrong field name
    buys here, since an unrecognised shape becomes a non-actionable message and a 200.

    The ticket is the thread and the comment is the turn, so the contact is the requester
    and the deduplication key has to name the comment — keying on the ticket alone would
    make every reply after the first a duplicate of the first.
    """
    latest = payload.get("latest_comment") or {}
    ticket_id = str(payload.get("ticket_id") or "")
    requester = payload.get("requester") or {}
    comment_id = latest.get("id") or payload.get("comment_id")
    body = latest.get("body") or payload.get("comment_body") or ""

    # An internal note is not a turn: the customer never sees it, so answering it would put
    # the agent in a conversation with the support team. ``is_public`` is absent from the
    # legacy template, and absent means public — the shape that predates the flag was only
    # ever wired to public comments.
    if latest.get("is_public") is False:
        return InboundMessage("", "", "")

    # Tag loop-prevention: if the ticket carries `enxame_agent`, the turn was triggered by
    # an agent's own previous comment. Dropping it prevents recursive auto-response loops.
    tags = payload.get("tags") or (payload.get("ticket") or {}).get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    if "enxame_agent" in tags:
        return InboundMessage("", "", "")

    return InboundMessage(
        external_contact_id=str(ticket_id or requester.get("id") or ""),
        external_message_id=f"{ticket_id}:{comment_id}" if ticket_id and comment_id else "",
        content=str(body),
        contact_metadata={key: requester[key] for key in ("name", "email") if requester.get(key)}
        | ({"ticket_id": ticket_id} if ticket_id else {}),
    )


def _from_intercom(payload: dict[str, Any]) -> InboundMessage:
    """An Intercom ``notification_event``, keyed on the notification id.

    The envelope's own ``id`` (``notif_...``) is the deduplication key rather than the
    conversation id under ``data.item.id``: the conversation id is constant for the life of
    the conversation, so keying on it would make every reply after the first a duplicate —
    the same mistake ``_from_zendesk`` avoids by naming the comment.

    The contact comes from ``data.item.contacts.contacts[0]`` and the text from
    ``data.item.source.body``, which since API v2.15 is plain text rather than HTML.
    """
    item = (payload.get("data") or {}).get("item") or {}
    source = item.get("source") or {}
    contacts = ((item.get("contacts") or {}).get("contacts")) or []
    contact = contacts[0] if contacts else {}
    conversation_id = str(item.get("id") or "")
    return InboundMessage(
        external_contact_id=str(contact.get("id") or conversation_id),
        external_message_id=str(payload.get("id") or ""),
        content=str(source.get("body") or ""),
        contact_metadata=({key: contact[key] for key in ("name", "email") if contact.get(key)})
        | ({"conversation_id": conversation_id} if conversation_id else {}),
    )


_EXTRACTORS = {
    ChannelType.WHATSAPP: _from_whatsapp,
    ChannelType.TELEGRAM: _from_telegram,
    ChannelType.ZENDESK: _from_zendesk,
    ChannelType.INTERCOM: _from_intercom,
}


def extract_inbound(channel_type: ChannelType, payload: dict[str, Any]) -> InboundMessage:
    """The turn this delivery carries, or an empty one if it carries none.

    Never raises on a shape we do not recognise. A webhook that 500s is a webhook the sender
    retries forever and eventually disables, so an unparseable delivery becomes a
    non-actionable message and an honest 200.
    """
    if "external_contact_id" in payload:
        return InboundMessage(
            external_contact_id=str(payload["external_contact_id"]),
            external_message_id=str(payload.get("external_message_id") or ""),
            content=str(payload.get("content") or ""),
            contact_metadata=dict(payload.get("contact_metadata") or {}),
            media_urls=list(payload.get("media_urls") or []),
        )
    extractor = _EXTRACTORS.get(channel_type)
    if extractor is None:
        return InboundMessage("", "", "")
    return extractor(payload)
