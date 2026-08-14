"""Triggers: register one, change it, fire it by hand, and rotate its token.

Thin in the same way ``routes.tools`` is thin. What a valid trigger looks like belongs to
``TriggerCreate``, what a stored row means belongs to ``db.repositories``, and what happens
when one fires belongs to ``services.trigger_firing`` — the same function the webhook ingress
and the tick call, because a run started by a button and a run started by a schedule must not
be two different things.

Three decisions are genuinely this layer's.

*The token is written here and shown once.* ``TriggerCreate`` has no field for it and
``TriggerOut`` has nowhere to put it; only the 201 and the regeneration answer carry one. A
token that could be read back at any time would be a password in a list view.

*A cycle is a warning in the response body, not a status.* Refusing would rule out the loop
an operator meant to build (§5.2.1); saying nothing would let them build one without knowing.
It rides on the 201 because that is the one moment they are looking.

*The first ``PATCH`` in this codebase.* Partial update means "absent" and ``null`` are
different things, and the difference is read off ``model_fields_set`` rather than from
truthiness — a client clearing ``timezone`` sends ``null``, and a client renaming a trigger
must not have its schedule wiped as a side effect.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import structlog
from fastapi import APIRouter, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError

from enxame.api.deps import SessionDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.routes.agents import AGENT_NOT_ACTIVE, AGENT_NOT_FOUND, enqueue_run
from enxame.api.schemas import (
    CronPreview,
    CronPreviewOut,
    TriggerCreate,
    TriggerCreated,
    TriggerFire,
    TriggerList,
    TriggerOut,
    TriggerPatch,
    TriggerTokenOut,
)
from enxame.db.models import TriggerRow
from enxame.db.repositories import AgentRepository, TriggerRepository
from enxame.domain.models import RunStatus, TriggerType, new_webhook_token
from enxame.services import trigger_firing
from enxame.services.chaining import describe_cycle
from enxame.services.trigger_firing import fire
from enxame.services.trigger_scheduler import ScheduleError, next_occurrence, preview_occurrences

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/triggers", tags=["triggers"])

TRIGGER_NOT_FOUND = "trigger not found"
NOT_A_WEBHOOK = "only a webhook trigger has a token"


async def publish(run_id: str) -> None:
    """See ``routes.hooks.publish``: ``delay`` blocks, so it goes to a worker thread."""
    await run_in_threadpool(enqueue_run, run_id)


def _out(row: TriggerRow) -> TriggerOut:
    return TriggerOut(
        id=str(row.id),
        name=row.name,
        type=row.type,
        agent_id=str(row.agent_id),
        input_template=row.input_template,
        cron_expression=row.cron_expression,
        timezone=row.timezone,
        source_agent_id=str(row.source_agent_id) if row.source_agent_id else None,
        on_status=list(row.on_status) if row.on_status else None,
        enabled=row.enabled,
        # A boolean and never the value. Same discipline as ``ProviderOut.configured``.
        has_webhook_token=row.webhook_token is not None,
        next_run_at=row.next_run_at,
        last_run_at=row.last_run_at,
        created_at=row.created_at,
    )


def _first_run_at(payload: TriggerCreate) -> datetime | None:
    """When a new cron trigger is first due, or ``None`` for every other type.

    Computed at registration rather than left null and filled in by the first tick: the tick
    only selects rows whose ``next_run_at`` is set and past, so a null would mean a schedule
    that never becomes due — and the form shows this value the moment the trigger is created.
    """
    if payload.type is not TriggerType.CRON:
        return None
    return next_occurrence(
        payload.cron_expression or "", payload.timezone or "UTC", datetime.now(UTC)
    )


@router.get("", response_model=TriggerList)
async def list_triggers(session: SessionDep, agent_id: uuid.UUID | None = None) -> TriggerList:
    """Every trigger, newest first, optionally only one agent's. Uncapped, like the tools.

    Triggers only appear when a human registers one, so this list grows at human speed —
    unlike runs, where the cap exists. A cap without a cursor here would hide the oldest
    trigger from the page an operator uses to find it.
    """
    rows = await TriggerRepository(session).list(agent_id)
    return TriggerList(items=[_out(row) for row in rows])


@router.post("", response_model=TriggerCreated, status_code=status.HTTP_201_CREATED)
async def create_trigger(payload: TriggerCreate, session: SessionDep) -> TriggerCreated:
    """Register a trigger. A webhook gets its token here, and this is the only time it is shown."""
    repo = TriggerRepository(session)
    agents = AgentRepository(session)
    if await agents.get_row(payload.agent_id) is None:
        # Checked rather than left to the foreign key: an ``IntegrityError`` does not carry
        # which constraint refused in any form this layer can read, so the handler below
        # would answer with the wrong sentence.
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.AGENT_NOT_FOUND, AGENT_NOT_FOUND
        )
    if (
        payload.source_agent_id is not None
        and await agents.get_row(payload.source_agent_id) is None
    ):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.SOURCE_AGENT_NOT_FOUND,
            "source agent not found",
        )

    warning = None
    if payload.type is TriggerType.AGENT_COMPLETION and payload.source_agent_id is not None:
        warning = await describe_cycle(
            session, source_agent_id=payload.source_agent_id, agent_id=payload.agent_id
        )

    token = new_webhook_token() if payload.type is TriggerType.WEBHOOK else None
    on_status = payload.on_status
    if payload.type is TriggerType.AGENT_COMPLETION and on_status is None:
        # The default the design states (§4.4). Applied here rather than as a column default
        # so that the stored row says what it does: a reader of the table should not have to
        # know which nulls mean "succeeded" and which mean "not applicable".
        on_status = [RunStatus.SUCCEEDED]

    try:
        row = await repo.create(
            name=payload.name,
            type=str(payload.type),
            agent_id=payload.agent_id,
            input_template=payload.input_template,
            cron_expression=payload.cron_expression,
            timezone=payload.timezone,
            webhook_token=token,
            source_agent_id=payload.source_agent_id,
            on_status=[str(item) for item in on_status] if on_status else None,
            enabled=payload.enabled,
            next_run_at=_first_run_at(payload),
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.TRIGGER_CONFLICT,
            "the trigger conflicts with one already stored",
        ) from exc

    if warning:
        logger.info("trigger.cycle_registered", trigger_id=str(row.id), warning=warning)
    return TriggerCreated(**_out(row).model_dump(), webhook_token=token, cycle_warning=warning)


@router.get("/{trigger_id}", response_model=TriggerOut)
async def get_trigger(trigger_id: uuid.UUID, session: SessionDep) -> TriggerOut:
    row = await TriggerRepository(session).get(trigger_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TRIGGER_NOT_FOUND, TRIGGER_NOT_FOUND)
    return _out(row)


@router.patch("/{trigger_id}", response_model=TriggerOut)
async def patch_trigger(
    trigger_id: uuid.UUID, payload: TriggerPatch, session: SessionDep
) -> TriggerOut:
    """Change what may be changed. Absent fields are left alone; ``null`` clears one."""
    repo = TriggerRepository(session)
    row = await repo.get(trigger_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TRIGGER_NOT_FOUND, TRIGGER_NOT_FOUND)

    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(
            row, field, [str(item) for item in value] if field == "on_status" and value else value
        )

    # A changed expression or zone means the stored ``next_run_at`` describes the old
    # schedule. Recomputed from *now* rather than from the old instant, because there is no
    # continuity to preserve: this is a different schedule.
    if row.type == str(TriggerType.CRON) and ({"cron_expression", "timezone"} & set(changes)):
        try:
            row.next_run_at = next_occurrence(
                row.cron_expression or "", row.timezone or "UTC", datetime.now(UTC)
            )
        except ScheduleError as exc:
            await session.rollback()
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.SCHEDULE_INVALID, str(exc)
            ) from exc

    await session.commit()
    return _out(row)


@router.delete("/{trigger_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_trigger(trigger_id: uuid.UUID, session: SessionDep) -> None:
    """Remove a trigger. The runs it produced stay, with ``trigger_id`` set to null.

    ``ON DELETE SET NULL`` rather than ``CASCADE`` (see the migration): deleting a trigger
    must not delete the record of what it did, which is wanted most exactly when somebody is
    deleting things to make it stop.
    """
    repo = TriggerRepository(session)
    row = await repo.get(trigger_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TRIGGER_NOT_FOUND, TRIGGER_NOT_FOUND)
    await repo.delete(row)
    await session.commit()


@router.post("/{trigger_id}/fire", status_code=status.HTTP_202_ACCEPTED)
async def fire_trigger(
    trigger_id: uuid.UUID, payload: TriggerFire, session: SessionDep
) -> dict[str, str]:
    """Fire a trigger now, with a payload of the operator's choosing (F2.3).

    The main way a webhook or a schedule is debugged: the template resolves against the
    payload given here exactly as it would against a real delivery, and the resulting run
    carries the same note recording what it was fired with.

    No idempotency key. This is a human pressing a button and meaning it; deduplicating two
    presses onto one run would make "run it again" impossible.
    """
    row = await TriggerRepository(session).get(trigger_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TRIGGER_NOT_FOUND, TRIGGER_NOT_FOUND)

    outcome = await fire(session, row, {"payload": payload.payload}, publish=publish)
    if outcome.refusal in trigger_firing.NOT_ACTIVE_REFUSALS:
        raise ApiError(status.HTTP_409_CONFLICT, ErrorCode.AGENT_NOT_ACTIVE, AGENT_NOT_ACTIVE)
    if outcome.refusal == trigger_firing.RUN_NOT_QUEUED:
        raise ApiError(
            status.HTTP_503_SERVICE_UNAVAILABLE, ErrorCode.RUN_NOT_QUEUED, outcome.refusal or ""
        )
    if outcome.run is None:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            ErrorCode.FIRING_FAILED,
            outcome.refusal or TRIGGER_NOT_FOUND,
        )
    return {"run_id": str(outcome.run.id), "status": outcome.run.status}


@router.post("/{trigger_id}/token", response_model=TriggerTokenOut)
async def regenerate_token(trigger_id: uuid.UUID, session: SessionDep) -> TriggerTokenOut:
    """Issue a new token and invalidate the old one.

    The mitigation the design's decision requires. Putting the credential in the URL (§4.4)
    means it travels through access logs, reverse proxies, browser history and ``Referer``
    headers — so a leak is a question of when, and a secret that cannot be rotated stops
    being a secret the first time it happens.

    Destructive by design: every sender configured with the old URL starts receiving 404s
    the moment this returns. That is the point of it.
    """
    repo = TriggerRepository(session)
    row = await repo.get(trigger_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TRIGGER_NOT_FOUND, TRIGGER_NOT_FOUND)
    if row.type != str(TriggerType.WEBHOOK):
        raise ApiError(status.HTTP_409_CONFLICT, ErrorCode.TRIGGER_NOT_A_WEBHOOK, NOT_A_WEBHOOK)

    row.webhook_token = new_webhook_token()
    await session.commit()
    logger.info("trigger.token_regenerated", trigger_id=str(trigger_id))
    return TriggerTokenOut(webhook_token=row.webhook_token)


@router.post("/preview", response_model=CronPreviewOut)
async def preview_cron(payload: CronPreview) -> CronPreviewOut:
    """The next occurrences of an expression, before any trigger is stored.

    No session: nothing is read or written. This exists because a cron expression is written
    wrong quietly and often, and five real timestamps in the operator's own zone is the only
    thing that turns that into a visible mistake before the first fire.
    """
    try:
        occurrences = preview_occurrences(
            payload.cron_expression, payload.timezone, datetime.now(UTC), count=payload.count
        )
    except ScheduleError as exc:
        # Reachable despite the validators: an expression can be well formed and still name
        # no instant that exists — 30 February, or a minute the zone deletes every year.
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.SCHEDULE_INVALID, str(exc)
        ) from exc
    return CronPreviewOut(occurrences=occurrences)
