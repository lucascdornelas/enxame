"""The monthly cost ceiling: what a month's spend means for an agent (spec §5.5).

Arithmetic and nothing else. What the spend *is* comes from ``AgentRepository``, and what
happens as a result is written by ``services.cost_ceiling``; the decision between them is
here, where the boundary cases can be asserted without a run, a worker or a clock.

**The two thresholds are the design's.** 80% warns, 100% pauses, and the pause is manual to
undo — §5.5 rejects automatic monthly resumption because it would hide an agent in a loop.

**The granularity is one run, and that is worth saying out loud.** The ceiling is evaluated
after a run finishes, not during it, so a single run can carry the month past the line rather
than up to it. Evaluating per event would mean a ``SUM`` over ``runs`` on every step of every
run, which is a cost paid continuously against a limit that is crossed once. What this buys
is a ceiling that holds to within one run's spend; a ceiling imagined as exact is a promise
somebody will discover is false when the invoice arrives.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

# §5.5's warning threshold, as a share of the ceiling.
WARN_AT = Decimal("0.8")


class CapVerdict(StrEnum):
    """What this month's spend means. Three outcomes, and each has one writer.

    ``OK`` is silence — the ordinary answer for the ordinary run, and also the answer for a
    month the operator has already been warned about or has explicitly resumed. Saying
    nothing is a feature: a warning that fires on every run between 80% and 100% is a warning
    nobody reads, and that band is where a busy month mostly lives.
    """

    OK = "ok"
    WARN = "warn"
    PAUSE = "pause"


def evaluate_cap(
    *,
    spent: Decimal,
    cap: Decimal | None,
    month: str,
    warned_month: str | None = None,
    override_month: str | None = None,
) -> CapVerdict:
    """What to do about ``spent`` against ``cap`` in ``month``.

    ``month`` is a ``YYYY-MM`` string rather than a date, because that is the granularity of
    every question here and it is what the two marks store. Comparing strings is exact for
    this format and needs no timezone.

    The order of the checks is the whole of the logic:

    1. **No cap** — nothing to enforce. The column is nullable and null is the default.
    2. **An override for this month** — the operator has seen the number and said continue
       (``POST /agents/{id}/resume``). Without this the resume button lasts exactly one run:
       the month's spend does not go down, so the next run finds the same excess and pauses
       the agent again. It silences the warning too, which is the same argument — telling
       somebody about a decision they just made is noise.
    3. **At or over the ceiling** — pause. ``>=`` because a run landing exactly on the number
       has spent the whole budget.
    4. **At or over 80%, and not yet warned this month** — warn once.

    A cap of zero is a legitimate ceiling meaning "this agent must not spend", and it reaches
    step 3 like any other. A negative one should never be stored — the API refuses it — and is
    treated as zero rather than ignored, because a ceiling that fails open on an unexpected
    value is a ceiling with a hole in it.
    """
    if cap is None:
        return CapVerdict.OK
    if override_month is not None and override_month == month:
        return CapVerdict.OK

    ceiling = max(cap, Decimal(0))
    if spent >= ceiling:
        return CapVerdict.PAUSE
    if spent >= ceiling * WARN_AT and warned_month != month:
        return CapVerdict.WARN
    return CapVerdict.OK


def month_window(now: datetime) -> tuple[str, datetime, datetime]:
    """The month ``now`` falls in: its label, and the half-open interval to sum over.

    Returns ``(label, start, end)`` where ``label`` is ``YYYY-MM`` — the form both marks on
    ``agents`` store — and ``start <= created_at < end`` is the filter for the month's runs.

    **Half-open on purpose.** A closed interval has to name a last instant, and whichever
    instant it names is a run stamped after it that nobody counted. ``< end`` has no such
    gap, whatever resolution the column turns out to have.

    **In UTC, always.** Every timestamp in this system is stored with a zone and compared in
    UTC, and a month that began at local midnight would put the ceiling's boundary wherever
    the worker happens to run. An operator in São Paulo bills in the same months as one in
    Berlin, and the alternative is a per-agent timezone this design does not have.
    """
    moment = now.astimezone(UTC)
    start = datetime(moment.year, moment.month, 1, tzinfo=UTC)
    # By year and month arithmetic rather than by adding days: months are 28 to 31 days long
    # and December has to roll the year over, which is exactly the case a day count gets
    # wrong once a year.
    end = (
        datetime(moment.year + 1, 1, 1, tzinfo=UTC)
        if moment.month == 12
        else datetime(moment.year, moment.month + 1, 1, tzinfo=UTC)
    )
    return f"{moment.year:04d}-{moment.month:02d}", start, end


def window_for(month: str) -> tuple[datetime, datetime]:
    """The half-open interval a ``YYYY-MM`` label covers.

    The inverse of ``month_window``'s first return value, and it exists so a caller can ask
    about a month that is not the current one — a dashboard showing last month's spend, an
    invoice being checked. Raises ``ValueError`` on anything that is not a month, which is
    what lets the route refuse ``2026-13`` rather than quietly answering for today.
    """
    year, _, index = month.partition("-")
    if len(year) != 4 or len(index) != 2 or not (year + index).isdigit():
        raise ValueError(f"not a month: {month!r} (expected YYYY-MM)")
    number = int(index)
    if not 1 <= number <= 12:
        raise ValueError(f"not a month: {month!r} (month must be 01 to 12)")

    start = datetime(int(year), number, 1, tzinfo=UTC)
    end = (
        datetime(int(year) + 1, 1, 1, tzinfo=UTC)
        if number == 12
        else datetime(int(year), number + 1, 1, tzinfo=UTC)
    )
    return start, end
