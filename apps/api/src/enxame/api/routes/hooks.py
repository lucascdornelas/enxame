"""The public webhook ingress: ``POST /hooks/{token}``.

The one endpoint in this application that is reachable without a user session, and every
decision below follows from that.

**Outside ``/api/v1``** (§6.4). The versioned prefix belongs to the interface's own API,
which the browser reaches through a same-origin proxy; this path is handed to somebody else's
system and pasted into their configuration, so it is not something to renumber.

**The token is the whole authentication, and it travels in the URL.** That is the design's
decision (§4.4) and it stands — a URL is what a webhook sender can be configured with, and
requiring a header would rule out half of them. What it costs is that the credential passes
through every access log, reverse proxy, browser history and ``Referer`` between the sender
and this process, so two mitigations are mandatory rather than optional: the path is redacted
before anything logs it (``api.main.RedactHookTokens``), and a token can be regenerated
(``POST /triggers/{id}/token``). A secret that cannot be rotated is not a secret after its
first leak.

**404 says nothing.** An unknown token and a disabled trigger produce the same status and the
same sentence. Distinguishing them turns this endpoint into an oracle: a caller with a list
of guesses learns which ones name a real trigger, which is most of the work of using one.

**The body is read with a ceiling, while it arrives.** Whatever is posted here ends up in the
run's input and therefore in a model's context, which is paid for by the token — so an
unbounded body is an attack on the bill and on the context window at once. Buffering it first
and measuring afterwards would be the attack working, so the limit is applied to the stream,
the same discipline ``TOOL_MAX_RESPONSE_BYTES`` already applies to a tool's response.

**Idempotency is the database's** — see ``services.trigger_firing``. What this module decides
is only where the key comes from: the ``Idempotency-Key`` header when the sender offers one,
and otherwise the SHA-256 of the body (§6.3). The fallback has a consequence worth stating
out loud, because nobody will remember it in six months: two identical bodies are the *same*
delivery as far as this endpoint is concerned, so a sender retrying by hand after a failure
gets the original run back rather than a new one. A sender that needs otherwise sends the
header, which is exactly what the header is for.
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Header, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from enxame.api.deps import SessionDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.routes.agents import enqueue_run
from enxame.config import get_settings
from enxame.db.repositories import TriggerRepository
from enxame.domain.models import TriggerType
from enxame.services import trigger_firing
from enxame.services.trigger_firing import fire

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/hooks", tags=["hooks"])

# One sentence for both refusals. See the module docstring on why they cannot differ.
HOOK_NOT_FOUND = "no webhook is listening on this address"

BODY_TOO_LARGE = "the request body is larger than this deployment accepts"
BODY_NOT_JSON = "the request body must be JSON"


async def publish(run_id: str) -> None:
    """Hand the run to the worker queue without stopping the event loop.

    ``delay`` is a blocking publish and Celery's ``task_publish_retry`` sleeps between
    attempts, so an unreachable broker would otherwise stall every request in flight for as
    long as the retries take.
    """
    await run_in_threadpool(enqueue_run, run_id)


async def read_capped_body(request: Request, limit: int) -> bytes:
    """The body, or a 413 raised before the rest of it has been read.

    Two checks and not one. ``Content-Length`` is refused first because it costs nothing and
    stops the transfer before it starts, and the running total is what actually holds — a
    header is whatever the sender wrote there, and a chunked request has none at all.
    """
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE, ErrorCode.WEBHOOK_BODY_TOO_LARGE, BODY_TOO_LARGE
        )

    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise ApiError(
                status.HTTP_413_CONTENT_TOO_LARGE,
                ErrorCode.WEBHOOK_BODY_TOO_LARGE,
                BODY_TOO_LARGE,
            )
        chunks.append(chunk)
    return b"".join(chunks)


def parse_payload(body: bytes) -> Any:
    """The body as JSON. An empty body is an empty object, not an error.

    Plenty of senders announce an event with no interesting fields, and refusing those would
    mean a trigger that cannot be used as a plain "something happened" signal.
    """
    if not body.strip():
        return {}
    try:
        return json.loads(body)
    except ValueError as exc:
        raise ApiError(
            status.HTTP_400_BAD_REQUEST, ErrorCode.WEBHOOK_BODY_NOT_JSON, BODY_NOT_JSON
        ) from exc


def idempotency_key(header: str | None, body: bytes) -> str:
    """The key this delivery is deduplicated on: the sender's, or the body's digest."""
    if header:
        return header
    return hashlib.sha256(body).hexdigest()


@router.post("/{token}")
async def receive(
    token: str,
    request: Request,
    session: SessionDep,
    idempotency_key_header: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    """Accept a delivery and start a run. 202 for a new one, 200 for one already made."""
    body = await read_capped_body(request, get_settings().webhook_max_body_bytes)
    payload = parse_payload(body)

    trigger = await TriggerRepository(session).get_by_token(token)
    if trigger is None or trigger.type != str(TriggerType.WEBHOOK) or not trigger.enabled:
        # Logged with the trigger id rather than the token — which is a credential — and
        # only when there *is* one: an unknown token has nothing to say beyond the count of
        # attempts, and writing it down would put it in the log this endpoint is at pains to
        # keep it out of.
        logger.info(
            "hook.refused",
            trigger_id=str(trigger.id) if trigger else None,
            reason="disabled" if trigger else "unknown_token",
        )
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.WEBHOOK_NOT_FOUND, HOOK_NOT_FOUND)

    outcome = await fire(
        session,
        trigger,
        {"payload": payload},
        publish=publish,
        idempotency_key=idempotency_key(idempotency_key_header, body),
    )

    if outcome.refusal in trigger_firing.NOT_ACTIVE_REFUSALS:
        # The same 409 the manual route answers, and the same word — an operator reading a
        # sender's error and an operator reading a rejected click should see one refusal.
        raise ApiError(status.HTTP_409_CONFLICT, ErrorCode.AGENT_NOT_ACTIVE, outcome.refusal or "")
    if outcome.refusal == trigger_firing.RUN_NOT_QUEUED:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE, ErrorCode.RUN_NOT_QUEUED, outcome.refusal or ""
        )
    if outcome.run is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            ErrorCode.FIRING_FAILED,
            outcome.refusal or HOOK_NOT_FOUND,
        )

    # 202 for a run that was created, 200 for one a previous delivery of the same key already
    # made. The distinction is the sender's answer to "did my retry do anything?", and it is
    # the reason a resend is not an error.
    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED if outcome.created else status.HTTP_200_OK,
        content={"run_id": str(outcome.run.id), "status": outcome.run.status},
    )
