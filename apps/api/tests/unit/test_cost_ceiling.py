"""Applying the monthly ceiling to an agent after one of its runs finishes.

The arithmetic is `domain.governance`'s and is tested there. What this file covers is the
half that writes: which columns move, when nothing moves at all, and — the one that matters
— that a run which has already finished is never harmed by the bookkeeping about it.

The store is a double rather than a database. What is being claimed is the *service's*
behaviour: that a verdict becomes a pause, that a warning is recorded once, that a failure
to read the spend is swallowed. That Postgres sums a column correctly is a different claim
and belongs to the integration suite.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from enxame.services.cost_ceiling import CeilingOutcome, apply_cost_ceiling

AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
NOW = datetime(2026, 8, 14, 19, 30, tzinfo=UTC)


class FakeCapStore:
    """Everything the service asks of storage, and a record of what it wrote."""

    def __init__(
        self,
        *,
        cap: str | None = "100",
        spent: str = "0",
        status: str = "active",
        warned_month: str | None = None,
        override_month: str | None = None,
        raises: Exception | None = None,
    ) -> None:
        self.cap = None if cap is None else Decimal(cap)
        self.spent = Decimal(spent)
        self.status = status
        self.warned_month = warned_month
        self.override_month = override_month
        self._raises = raises
        self.paused: list[str] = []
        self.warned: list[str] = []

    async def cap_state(
        self, agent_id: uuid.UUID
    ) -> tuple[Decimal | None, str, str | None, str | None]:
        if self._raises is not None:
            raise self._raises
        return self.cap, self.status, self.warned_month, self.override_month

    async def month_to_date_cents(
        self, agent_id: uuid.UUID, start: datetime, end: datetime
    ) -> Decimal:
        return self.spent

    async def pause_for_cost(self, agent_id: uuid.UUID, month: str) -> None:
        self.paused.append(month)

    async def mark_warned(self, agent_id: uuid.UUID, month: str) -> None:
        self.warned.append(month)


async def test_an_agent_without_a_ceiling_is_not_even_summed() -> None:
    """The common case, and it has to cost nothing.

    Most agents have no cap, and every run of every one of them reaches this service. Summing
    a month of runs to discover there is no ceiling to compare it against would be a query
    per run for an answer known before it is made.
    """
    store = FakeCapStore(cap=None, spent="999")

    outcome = await apply_cost_ceiling(store, AGENT_ID, now=NOW)

    assert outcome is CeilingOutcome.NO_CEILING
    assert store.paused == []
    assert store.warned == []


async def test_a_run_inside_the_ceiling_writes_nothing() -> None:
    store = FakeCapStore(cap="100", spent="30")

    outcome = await apply_cost_ceiling(store, AGENT_ID, now=NOW)

    assert outcome is CeilingOutcome.WITHIN
    assert store.paused == []
    assert store.warned == []


async def test_four_fifths_of_the_way_marks_the_month_as_warned() -> None:
    """The mark is what keeps this to once a month. Without it the 80-to-100 band — where a
    busy month mostly lives — warns on every run."""
    store = FakeCapStore(cap="100", spent="85")

    outcome = await apply_cost_ceiling(store, AGENT_ID, now=NOW)

    assert outcome is CeilingOutcome.WARNED
    assert store.warned == ["2026-08"]
    assert store.paused == []


async def test_reaching_the_ceiling_pauses_the_agent() -> None:
    store = FakeCapStore(cap="100", spent="140")

    outcome = await apply_cost_ceiling(store, AGENT_ID, now=NOW)

    assert outcome is CeilingOutcome.PAUSED
    assert store.paused == ["2026-08"]


async def test_an_agent_that_is_not_active_is_left_alone() -> None:
    """Pausing a paused agent would overwrite the reason somebody else wrote — and an
    archived one is not going to run whatever this service decides."""
    store = FakeCapStore(cap="100", spent="140", status="paused")

    outcome = await apply_cost_ceiling(store, AGENT_ID, now=NOW)

    assert outcome is CeilingOutcome.NOT_ACTIVE
    assert store.paused == []


async def test_a_resumed_month_is_not_paused_again() -> None:
    """D2 of the phase 4 plan, from the service's side: the spend does not go down when an
    operator resumes, so without the override this run would undo their decision."""
    store = FakeCapStore(cap="100", spent="140", override_month="2026-08")

    outcome = await apply_cost_ceiling(store, AGENT_ID, now=NOW)

    assert outcome is CeilingOutcome.WITHIN
    assert store.paused == []


async def test_a_month_already_warned_about_is_not_warned_again() -> None:
    store = FakeCapStore(cap="100", spent="85", warned_month="2026-08")

    outcome = await apply_cost_ceiling(store, AGENT_ID, now=NOW)

    assert outcome is CeilingOutcome.WITHIN
    assert store.warned == []


async def test_a_failure_to_read_the_spend_does_not_fail_the_run() -> None:
    """The run is finished, committed and correct before this service is called.

    Letting a bookkeeping error out of here would trade the work for the report — the same
    argument `RunExecutor._publish` makes about the event bus, and the same one §5.6 makes
    about a failed memory update. The ceiling is late by one run; the run is not lost.
    """
    store = FakeCapStore(raises=RuntimeError("the database went away"))

    outcome = await apply_cost_ceiling(store, AGENT_ID, now=NOW)

    assert outcome is CeilingOutcome.UNKNOWN
    assert store.paused == []


@pytest.mark.parametrize(
    ("spent", "expected"),
    [
        ("79.99", CeilingOutcome.WITHIN),
        ("80", CeilingOutcome.WARNED),
        ("99.99", CeilingOutcome.WARNED),
        ("100", CeilingOutcome.PAUSED),
    ],
)
async def test_the_thresholds_reach_the_service_unchanged(
    spent: str, expected: CeilingOutcome
) -> None:
    """The service is a thin shell over `evaluate_cap`, and this is what pins it there.

    The boundaries are asserted through the service as well as through the function because
    a shell that inverted a comparison, or read the spend against the wrong agent, would pass
    every test in `test_governance` and still enforce a different number than it reports.
    """
    store = FakeCapStore(cap="100", spent=spent)

    assert await apply_cost_ceiling(store, AGENT_ID, now=NOW) is expected
