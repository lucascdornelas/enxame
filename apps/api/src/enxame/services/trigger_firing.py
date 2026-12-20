"""Starting a run from a trigger — the only way any trigger does it.

Four callers arrive here: the webhook ingress, the tick task's schedules, the manual
``POST /triggers/{id}/fire``, and a chained ``agent_completion`` link. None of them invents a
second way to begin a run, and that is the whole design of this module. Phase 1 established
what a correct start looks like in ``api.routes.agents.run_agent`` — refuse a paused agent,
write the row, **commit before publishing**, and undo the row if the publish never reached
the broker — and every one of those points was paid for. Re-deriving them per trigger type
would mean re-deriving the mistakes too.

**The commit ordering is a guarantee, not a style.** A worker can claim a run before this
transaction closes; if the task is published first, that worker finds a row that does not
exist yet. So the row is durable before anybody is told about it, which in turn is what makes
a failed publish interesting: the run is committed and no worker will ever see it, and
``pending`` is also what a run merely waiting for a busy worker looks like — so it is not even
visible as a fault. ``RunRepository.abandon`` is the conditional UPDATE that ends it, and it
is conditional because a publish can raise *after* the broker took the message.

**Idempotency belongs to the database.** The unique index on
``(trigger_id, idempotency_key)`` decides; this module only reads its verdict off the
``IntegrityError``. A ``SELECT`` before the ``INSERT`` is check-then-act, and it loses the
race against the simultaneous resend — which is precisely the case idempotency exists to
handle, not an edge of it.

**Publishing is injected.** ``delay`` is a blocking publish that sleeps between retries, so
the two kinds of caller have to treat it differently: an HTTP handler wraps it in
``run_in_threadpool`` or it stops the event loop for every request in flight, while a Celery
task is already synchronous and needs no such thing. Passing the publisher in is also what
keeps this module in ``services`` — it never imports Celery, and a test replaces one
argument rather than patching a module.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import structlog
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.trigger_templating import render_trigger_input
from enxame.db.models import RunRow, TriggerRow
from enxame.db.repositories import AgentRepository, RunRepository
from enxame.domain.events import AgentEvent, StepType
from enxame.domain.models import AGENT_ACTIVE, AGENT_ARCHIVED_REFUSAL, AGENT_PAUSED, refusal_for

logger = structlog.get_logger(__name__)

Publisher = Callable[[str], Awaitable[None]]

AGENT_NOT_FOUND = "agent not found"

# Re-exported under this module's name rather than restated: the manual route and the run
# executor publish the same words, and an operator reading a rejected webhook and an operator
# reading a failed run have to be reading the same refusal.
AGENT_NOT_ACTIVE = AGENT_PAUSED

# Every word this service uses for "the agent will not run". A *set*, because the routes above
# decide an HTTP status by asking whether the refusal is this one — and with ``archived``
# joining ``paused`` in Phase 4 an equality against a single constant would answer 500 for the
# archived case, which is a fault report for a refusal the system made on purpose.
NOT_ACTIVE_REFUSALS = frozenset({AGENT_PAUSED, AGENT_ARCHIVED_REFUSAL})

# Stored on the run and returned to the caller, deliberately the same sentence — the row is
# where an operator looks afterwards, and it should not describe the failure differently from
# the response that reported it.
RUN_NOT_QUEUED = "the run could not be queued: the task broker did not accept it"

RUN_NOT_CREATED = "the run could not be created"


class PausedAgent(StrEnum):
    """What to do when the trigger points at an agent that is not active.

    Two answers, because the callers genuinely differ. A webhook or a manual fire has
    somebody waiting on a response, and the honest answer is a refusal with nothing written.
    A chained link has nobody waiting: refusing there would stop the pipeline *silently*, so
    the run is created already failed and the broken chain stays visible in the history.
    """

    REFUSE = "refuse"
    RECORD = "record"


@dataclass(frozen=True)
class FireOutcome:
    """What happened, in the three parts a caller has to distinguish.

    ``run`` with ``created=True`` is a new run; ``run`` with ``created=False`` is the run a
    previous delivery of the same key already made — which is a 200 rather than a 202, and
    the difference matters to whoever is resending. ``refusal`` set means nothing runs, and
    it carries the reason to put in the response.
    """

    run: RunRow | None
    created: bool
    refusal: str | None = None


@dataclass(frozen=True)
class _TriggerFacts:
    """Everything ``fire`` needs off the trigger row, read once before any write.

    Not tidiness. The duplicate-key path calls ``session.rollback()``, which expires every
    instance in the session — so reading ``trigger.id`` afterwards makes SQLAlchemy reload
    the row, and a lazy load from async code raises ``MissingGreenlet`` from deep inside the
    library, naming nothing that leads back here. Found by the integration test for a resent
    webhook, which is the only place that path runs.
    """

    id: uuid.UUID
    agent_id: uuid.UUID
    name: str
    type: str
    input_template: str

    @classmethod
    def of(cls, trigger: TriggerRow) -> _TriggerFacts:
        return cls(
            id=trigger.id,
            agent_id=trigger.agent_id,
            name=trigger.name,
            type=trigger.type,
            input_template=trigger.input_template,
        )


def _note(trigger: _TriggerFacts, context: dict[str, Any], missing: list[str]) -> AgentEvent:
    """The step that makes a triggered run auditable.

    Written before anything the agent does, and it carries the payload exactly as it
    arrived. Two different readers need it. The first is whoever asks "why did the agent talk
    about an empty order number?" — answered by ``missing_placeholders``, because a template
    resolves an absent field to nothing and continues by design (§4.4), and a warning that
    reached only the deployment's log is no help to someone reading one run. The second is
    whoever asks, later, why the agent did something nobody asked for: the payload is
    attacker-controlled text that went verbatim into a model's prompt, and this is the record
    that makes that attributable.

    ``iteration=0`` because the graph has not run; the note is about the run, not in it.
    """
    warnings = [
        f"the template placeholder {{{{ {path} }}}} was not present in the trigger payload "
        "and resolved to nothing"
        for path in missing
    ]
    return AgentEvent(
        type=StepType.NOTE,
        iteration=0,
        payload={
            "trigger": {"id": str(trigger.id), "name": trigger.name, "type": trigger.type},
            "context": context,
            "missing_placeholders": missing,
            "warnings": warnings,
        },
    )


async def fire(
    session: AsyncSession,
    trigger: TriggerRow,
    context: dict[str, Any],
    *,
    publish: Publisher,
    idempotency_key: str | None = None,
    parent_run_id: uuid.UUID | None = None,
    chain_depth: int = 0,
    paused_agent: PausedAgent = PausedAgent.REFUSE,
) -> FireOutcome:
    """Create the run this trigger asks for and hand it to a worker.

    ``context`` is the vocabulary the trigger's template is written against — ``payload`` for
    a webhook or a manual fire, ``source`` for a chained link. Nothing here inspects it; the
    templating resolves what it finds and reports what it did not.
    """
    facts = _TriggerFacts.of(trigger)

    agent = await AgentRepository(session).get_row(facts.agent_id)
    if agent is None:
        # Possible even though the foreign key is ``ON DELETE CASCADE``: the trigger row can
        # be read and the agent deleted before this line. Refused rather than raised — the
        # trigger is about to be cascaded away too.
        logger.warning("trigger.agent_missing", trigger_id=str(facts.id))
        return FireOutcome(run=None, created=False, refusal=AGENT_NOT_FOUND)

    # ``!= "active"`` rather than ``== "paused"``, matching the two gates Phase 1 already
    # wrote — and Phase 4 is the day those comments were written for: ``archived`` arrived and
    # no gate changed, only the word each one records.
    if agent.status != AGENT_ACTIVE and paused_agent is PausedAgent.REFUSE:
        return FireOutcome(run=None, created=False, refusal=refusal_for(agent.status))

    text, missing = render_trigger_input(facts.input_template, context)
    runs = RunRepository(session)

    ws_id = getattr(agent, "workspace_id", None) or getattr(facts, "workspace_id", None)
    if agent.status != AGENT_ACTIVE:
        run = await runs.create(
            facts.agent_id,
            text,
            workspace_id=ws_id,
            status="failed",
            error=refusal_for(agent.status),
            trigger_id=facts.id,
            idempotency_key=idempotency_key,
            parent_run_id=parent_run_id,
            chain_depth=chain_depth,
        )
        await runs.add_step(run.id, _note(facts, context, missing))
        await session.commit()
        logger.info("trigger.fired_into_paused_agent", trigger_id=str(facts.id))
        return FireOutcome(run=run, created=True)

    try:
        run = await runs.create(
            facts.agent_id,
            text,
            workspace_id=ws_id,
            trigger_id=facts.id,
            idempotency_key=idempotency_key,
            parent_run_id=parent_run_id,
            chain_depth=chain_depth,
        )
    except IntegrityError:
        if idempotency_key is None:
            # No key means no conflict this module knows how to read. Letting it out is the
            # point: reading an arbitrary constraint violation as "already exists" would
            # answer 200 with someone else's run, or with none at all.
            raise
        # PostgreSQL fails every further statement in an aborted transaction, so the
        # rollback is what makes the read below possible at all.
        await session.rollback()
        existing = await runs.find_by_idempotency(facts.id, idempotency_key)
        if existing is None:
            # The conflicting row was deleted between the insert and this read. Rare enough
            # to be a surprise and reported as one, rather than answered with a null run the
            # caller would have to have anticipated.
            logger.warning(
                "trigger.idempotent_run_vanished",
                trigger_id=str(facts.id),
                idempotency_key=idempotency_key,
            )
            return FireOutcome(run=None, created=False, refusal=RUN_NOT_CREATED)
        logger.info("trigger.duplicate_delivery", trigger_id=str(facts.id), run_id=str(existing.id))
        return FireOutcome(run=existing, created=False)

    await runs.add_step(run.id, _note(facts, context, missing))
    # Committed before the publish. See the module docstring: the ordering is the guarantee.
    await session.commit()
    run_id = str(run.id)

    try:
        await publish(run_id)
    except Exception as exc:  # noqa: BLE001 - every broker failure leaves the same thing behind
        # Blind on purpose, exactly as the manual route is: a broker client fails in as many
        # ways as there are layers under it, and all of them leave a committed ``pending``
        # run nobody was told about.
        if await runs.abandon(run.id, RUN_NOT_QUEUED):
            await session.commit()
            logger.error("trigger.enqueue_failed", trigger_id=str(facts.id), run_id=run_id)
            return FireOutcome(run=run, created=True, refusal=RUN_NOT_QUEUED)
        # It was no longer pending, so the message did reach the broker and a worker has the
        # run — the call raised on something that happened afterwards.
        await session.commit()
        logger.warning(
            "trigger.enqueue_raised_after_publish",
            trigger_id=str(facts.id),
            run_id=run_id,
            error=str(exc),
        )

    return FireOutcome(run=run, created=True)
