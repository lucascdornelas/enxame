"""Paging through runs against a real Postgres.

The unit tests prove the route builds a ``WHERE`` and hands back a cursor. What only the
database can answer is whether the page boundary is *correct* — and the case that decides it
is the one a double cannot produce: several runs sharing a ``created_at`` to the microsecond,
which is what a tick firing every due trigger in one pass creates.

The row-value comparison ``(created_at, id) < (…, …)`` is also Postgres's, not SQLAlchemy's.
It is the whole reason the ordering key is a pair, and a test against a fake session would
assert only that a clause was attached.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow
from enxame.db.repositories import RunPage, RunRepository

pytestmark = pytest.mark.integration

START = datetime(2026, 8, 13, 12, 0, 0, tzinfo=UTC)


async def an_agent_with_runs(created_at: list[datetime]) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """One agent and a run per timestamp given, answering the agent and the run ids."""
    async with get_session_factory()() as session:
        agent = AgentRow(name=f"paged_{uuid.uuid4().hex[:10]}", objective="Do the work.")
        session.add(agent)
        await session.flush()

        runs = [
            RunRow(agent_id=agent.id, input=f"run {n}", status="succeeded")
            for n in range(len(created_at))
        ]
        session.add_all(runs)
        await session.flush()
        # Assigned after the flush: ``created_at`` carries a server default, so setting it
        # before would be overwritten by the INSERT.
        for run, moment in zip(runs, created_at, strict=True):
            run.created_at = moment
        await session.commit()
        return agent.id, [run.id for run in runs]


async def page(
    agent_id: uuid.UUID, after: tuple[datetime, uuid.UUID] | None, limit: int
) -> RunPage:
    async with get_session_factory()() as session:
        return await RunRepository(session).list(agent_id, after, limit)


async def walk(agent_id: uuid.UUID, limit: int) -> list[uuid.UUID]:
    """Follow the cursor to the end, answering every run id seen, in order."""
    seen: list[uuid.UUID] = []
    after: tuple[datetime, uuid.UUID] | None = None
    # Bounded so a paginator that never terminates fails as a test rather than as a hang.
    for _ in range(20):
        result = await page(agent_id, after, limit)
        seen.extend(row.id for row in result.rows)
        if not result.has_more:
            return seen
        after = (result.rows[-1].created_at, result.rows[-1].id)
    raise AssertionError("the cursor never reached the end")


async def test_walking_the_pages_visits_every_run_exactly_once() -> None:
    """Five runs in pages of two: the whole history, in order, no repeats and no gaps."""
    moments = [START + timedelta(seconds=n) for n in range(5)]
    agent_id, run_ids = await an_agent_with_runs(moments)

    seen = await walk(agent_id, limit=2)

    # Newest first, so the reverse of the order they were created in.
    assert seen == list(reversed(run_ids))


async def test_runs_created_in_the_same_microsecond_are_all_reachable() -> None:
    """The case the ordering pair exists for, and the one a timestamp alone loses.

    A tick claims every due trigger in one pass and fires them together, so a shared
    ``created_at`` is ordinary rather than exotic. Keyed on the timestamp alone, the page
    boundary either skips the rest of that instant or serves it again for ever.
    """
    agent_id, run_ids = await an_agent_with_runs([START] * 4)

    seen = await walk(agent_id, limit=2)

    assert sorted(seen, key=str) == sorted(run_ids, key=str)
    assert len(seen) == len(set(seen))


async def test_a_run_created_while_paging_does_not_shift_the_pages_below_it() -> None:
    """The reason for a cursor rather than an offset.

    ``OFFSET`` re-counts from the top of a table that is growing underneath the reader, so a
    run arriving above the current position pushes one row from the next page onto a page
    already read — and the reader never sees it. A position is a row that exists, and what
    follows it does not move.
    """
    moments = [START + timedelta(seconds=n) for n in range(4)]
    agent_id, run_ids = await an_agent_with_runs(moments)

    first = await page(agent_id, None, limit=2)
    assert first.has_more

    async with get_session_factory()() as session:
        newest = RunRow(agent_id=agent_id, input="arrived mid-walk", status="succeeded")
        session.add(newest)
        await session.flush()
        newest.created_at = START + timedelta(seconds=99)
        await session.commit()

    rest = await walk_from(agent_id, (first.rows[-1].created_at, first.rows[-1].id), limit=2)

    # The newcomer sorts above the cursor and is therefore not on a later page — which is
    # correct, and the point: nothing already read is repeated and nothing is skipped.
    assert [row.id for row in first.rows] + rest == list(reversed(run_ids))


async def walk_from(
    agent_id: uuid.UUID, after: tuple[datetime, uuid.UUID], limit: int
) -> list[uuid.UUID]:
    seen: list[uuid.UUID] = []
    cursor: tuple[datetime, uuid.UUID] | None = after
    for _ in range(20):
        result = await page(agent_id, cursor, limit)
        seen.extend(row.id for row in result.rows)
        if not result.has_more:
            return seen
        cursor = (result.rows[-1].created_at, result.rows[-1].id)
    raise AssertionError("the cursor never reached the end")


async def test_the_agent_filter_is_the_databases_rather_than_the_pages() -> None:
    """Filtering after the fact is the defect this replaces.

    The page used to be the newest fifty across every agent, narrowed in the browser — so an
    agent with no run in that fifty showed an empty history rather than a truncated one, and
    a cron on another agent was enough to empty it.
    """
    mine, my_runs = await an_agent_with_runs([START + timedelta(seconds=n) for n in range(2)])
    # Newer runs belonging to somebody else, enough to fill a page on their own.
    await an_agent_with_runs([START + timedelta(minutes=n) for n in range(1, 6)])

    result = await page(mine, None, limit=2)

    assert sorted(row.id for row in result.rows) == sorted(my_runs)
    assert result.has_more is False
