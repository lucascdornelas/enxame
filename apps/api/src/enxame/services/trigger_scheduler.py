"""When a cron trigger fires next — arithmetic only, and the clock is always an argument.

Nothing here reads the current time, opens a session or knows what a run is. That is what
makes the three cases the design calls out (§3.6) testable at all: a zone that is not UTC, an
outage long enough to pass several occurrences, and the two daylight-saving transitions
cannot be produced from the real clock, and a scheduler whose behaviour is only observable in
October is one nobody has checked.

**Two things croniter does that this module undoes.**

*A wall-clock time the spring transition deletes.* On the morning the clocks go forward,
02:30 does not happen. croniter answers 03:00 for ``30 2 * * *`` that day — a time the
operator never scheduled. The design says such an occurrence is ignored, so every candidate
is checked back against the expression in local wall time, and one that no longer satisfies
it is skipped rather than moved.

*A wall-clock time the autumn transition repeats.* On the morning the clocks go back, 01:30
happens twice, an hour apart in real time, and croniter offers both. The design says it fires
once, so the second pass — which Python marks with ``fold=1`` — is skipped.

**No drift.** ``advance_schedule`` computes the next instant from the *scheduled* one, never
from ``now``. Computing from ``now`` adds the tick's lateness to every interval, and an 08:00
schedule is 08:04 by the end of the year.

Below the divider is the tick's other half: the two things it actually does with a session,
which the beat task composes and this module keeps together because they share a cadence.
Everything above the divider stays free of I/O, and that is what the DST tests depend on.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import structlog
from croniter import croniter
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.repositories import DocumentRepository, RunRepository, TriggerRepository
from enxame.services.trigger_firing import Publisher, fire

logger = structlog.get_logger(__name__)

# How many candidate instants ``next_occurrence`` will reject before giving up. Only skipped
# candidates consume it — a normal call uses one — so reaching it means an expression whose
# every occurrence falls in a deleted hour, which is a schedule that can never fire.
MAX_PROBES = 512

# How many missed occurrences ``advance_schedule`` will step through before it stops walking
# and computes from ``now`` instead. A minutely schedule and a year of downtime is over half a
# million steps; the answer after the cap is the same instant either way, and what the walk
# buys — an exact count of what was missed — stops being worth it long before then.
MAX_CATCH_UP = 10_000


class ScheduleError(Exception):
    """The schedule cannot be computed: a bad expression, an unknown zone, a naive instant."""


@dataclass(frozen=True)
class Advance:
    """Where a fired schedule goes next, and how much of it was missed.

    ``skipped`` is zero for a schedule that fired on time. Anything higher is an outage, and
    it is reported rather than inferred: the alternative is an operator noticing a gap in the
    run list weeks later and having no way to tell a missed schedule from a disabled one.
    """

    next_run_at: datetime
    skipped: int


def _zone(timezone: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone)
    except Exception as exc:
        raise ScheduleError(f"unknown time zone: {timezone}") from exc


def next_occurrence(expression: str, timezone: str, after: datetime) -> datetime:
    """The first instant this expression names strictly after ``after``, in UTC.

    ``after`` must carry a zone. A naive datetime is refused rather than assumed to be UTC:
    every timestamp in this system is stored with one, so an absent zone is a bug in the
    caller, and guessing would produce a schedule quietly wrong by the offset — the single
    hardest kind of scheduling fault to see.
    """
    if after.tzinfo is None:
        raise ScheduleError("the instant to schedule from must carry a time zone")
    if not croniter.is_valid(expression):
        raise ScheduleError(f"invalid cron expression: {expression}")

    zone = _zone(timezone)
    steps = croniter(expression, after.astimezone(zone))
    for _ in range(MAX_PROBES):
        candidate = steps.get_next(datetime)
        # The candidate's own wall clock, checked back against the expression. This is what
        # catches the deleted hour: croniter shifts 02:30 to 03:00 on the spring transition,
        # and 03:00 does not satisfy ``30 2 * * *``. Written as a property of the instant
        # rather than as a test for a transition date, so it holds for any zone and any rule
        # a future tzdata release invents.
        if not croniter.match(expression, candidate.replace(tzinfo=None)):
            continue
        # The second pass through a repeated hour. Skipped so the autumn transition produces
        # one run and not two — see the module docstring.
        if candidate.fold:
            continue
        return candidate.astimezone(UTC)

    raise ScheduleError(f"no occurrence of {expression} exists in {timezone}")


def advance_schedule(
    *, scheduled_for: datetime, expression: str, timezone: str, now: datetime
) -> Advance:
    """Where a schedule that has just fired goes next, counting what it passed over.

    ``scheduled_for`` is the instant the trigger was due — not the instant the tick noticed,
    which is always a little later. Starting from the scheduled time is the whole of the
    no-drift guarantee.

    Occurrences that fell during an outage are passed over rather than replayed. Three hours
    down on an hourly schedule is one run, not three: the work an agent does on a schedule is
    almost always about *now*, and three of them starting at once is three times the bill for
    two answers nobody wanted.
    """
    candidate = next_occurrence(expression, timezone, scheduled_for)
    skipped = 0
    while candidate <= now:
        if skipped >= MAX_CATCH_UP:
            # Long enough that walking is pointless. The destination is the same; only the
            # count is lost, and the log line says so by reporting the cap.
            return Advance(next_run_at=next_occurrence(expression, timezone, now), skipped=skipped)
        candidate = next_occurrence(expression, timezone, candidate)
        skipped += 1
    return Advance(next_run_at=candidate, skipped=skipped)


def preview_occurrences(
    expression: str, timezone: str, after: datetime, *, count: int = 5
) -> list[datetime]:
    """The next few occurrences, for the registration form to show before anything fires.

    Computed by the same function the tick uses rather than by a second implementation — a
    preview that agreed with the operator's expectation and disagreed with the scheduler
    would be worse than no preview at all.
    """
    occurrences: list[datetime] = []
    cursor = after
    for _ in range(count):
        cursor = next_occurrence(expression, timezone, cursor)
        occurrences.append(cursor)
    return occurrences


# --------------------------------------------------------------------------------------
# What the tick does with a session. Everything above this line is arithmetic.
# --------------------------------------------------------------------------------------

# The sweep's cutoff is this many soft time limits back. Two rather than one because a run
# that is merely *at* the limit is still alive and about to record its own outcome: the soft
# limit raises inside the task and the executor writes a terminal state, and a sweep that
# fired at 1× would mark a live run failed and then be overwritten by the truth a moment
# later — or, worse, not be.
ORPHAN_CUTOFF_MULTIPLIER = 2


async def run_due_schedules(session: AsyncSession, *, publish: Publisher, now: datetime) -> int:
    """Fire every cron trigger that is due and move each of them forward. Answers how many.

    **The advance is the claim, and it is committed before anything fires.** ``claim_due``
    holds a row lock that lives until this transaction ends, and ``fire`` commits — so
    firing inside the lock would release it halfway through the list and let an overlapping
    tick pick up the triggers not yet reached. Moving ``next_run_at`` into the future and
    committing first solves it without the lock: a trigger that is no longer due is not
    selected by the other tick at all.

    The cost of that ordering is the direction it fails in. A crash between the commit and
    the fire loses an occurrence; the reverse order would duplicate one. For a scheduler,
    missing a run is recoverable by hand and a duplicate is a second agent doing the same
    work and being paid for it — the same trade ``claim`` makes for redelivery.
    """
    triggers = TriggerRepository(session)
    due = await triggers.claim_due(now)
    if not due:
        return 0

    firing = []
    for trigger in due:
        try:
            advance = advance_schedule(
                scheduled_for=trigger.next_run_at or now,
                expression=trigger.cron_expression or "",
                timezone=trigger.timezone or "UTC",
                now=now,
            )
        except ScheduleError:
            # Stored valid and no longer computable — a zone withdrawn by a tzdata update is
            # the realistic way this happens. Disabled rather than left alone: it cannot fire
            # in any case, and leaving it due means this branch runs again every minute for
            # ever. Disabling puts it in front of the operator in the interface, where
            # ``enabled: false`` is a thing they can see and fix.
            logger.exception("tick.schedule_uncomputable", trigger_id=str(trigger.id))
            await triggers.disable(trigger)
            continue

        if advance.skipped:
            logger.warning(
                "tick.schedule_jumped",
                trigger_id=str(trigger.id),
                skipped=advance.skipped,
                next_run_at=advance.next_run_at.isoformat(),
            )
        await triggers.mark_fired(trigger, fired_at=now, next_run_at=advance.next_run_at)
        firing.append(trigger)

    await session.commit()

    fired = 0
    for trigger in firing:
        outcome = await fire(session, trigger, {"payload": {}}, publish=publish)
        if outcome.refusal is not None:
            # A paused agent, most often. Logged and stepped over: the schedule has already
            # moved on, and one trigger pointing at a paused agent must not stop the others.
            logger.info("tick.trigger_refused", trigger_id=str(trigger.id), refusal=outcome.refusal)
            continue
        fired += 1

    return fired


async def sweep_orphan_runs(session: AsyncSession, *, now: datetime, soft_time_limit: int) -> int:
    """End runs whose worker died, answering how many were found.

    The debt Phase 1 left, paid here: ``claim`` only accepts a *pending* run, so a run left
    ``running`` by a killed worker is refused by every redelivery for ever. See
    ``db.repositories._sweep_update``.
    """
    cutoff = now - timedelta(seconds=ORPHAN_CUTOFF_MULTIPLIER * soft_time_limit)
    swept = await RunRepository(session).sweep_orphans(cutoff)
    await session.commit()
    if swept:
        # Worth a line even though the recovery is automatic: this only happens when a
        # process died mid-run, and the count is the only signal an operator gets.
        logger.warning("tick.orphans_swept", count=swept, cutoff=cutoff.isoformat())
    return swept


async def sweep_stuck_documents(
    session: AsyncSession, *, now: datetime, soft_time_limit: int
) -> int:
    """End ingestions whose worker died, answering how many were found.

    The document half of ``sweep_orphan_runs``, and the fourth item on the Phase 3
    verification's list of what to do next. Same multiplier on the cutoff and for the same
    reason: a document *at* the limit is still being embedded and is about to record its own
    outcome, and marking it failed from here would race that write.

    ``INGESTION_SOFT_TIME_LIMIT`` rather than the run's, because that is the limit an
    ingestion actually runs under — thirty minutes against a run's ten (§5.4.1). Passing the
    run's would sweep a large PDF that is embedding exactly as designed.
    """
    cutoff = now - timedelta(seconds=ORPHAN_CUTOFF_MULTIPLIER * soft_time_limit)
    swept = await DocumentRepository(session).sweep_stuck(cutoff)
    await session.commit()
    if swept:
        logger.warning("tick.documents_swept", count=swept, cutoff=cutoff.isoformat())
    return swept
