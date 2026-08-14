"""The tick against a real Postgres — the two claims a session double cannot make.

Everything decidable without a server is in ``tests/unit/test_tick.py``: which writes happen,
in what order, and what the arithmetic answers. What is left here is PostgreSQL's own
behaviour, and it is load-bearing twice over:

* ``FOR UPDATE SKIP LOCKED`` really lets exactly one of two overlapping ticks take a due
  trigger. The beat publishes a tick a minute and a tick that runs longer than that overlaps
  the next one; without this, both read the same due rows and fire every schedule twice.
* the sweep's ``UPDATE`` really matches on ``started_at`` against a live clock, which is what
  recovers a run whose worker was killed — the debt Phase 1 left, where ``claim`` refuses
  every redelivery of such a run for ever.

No beat and no worker are running. The triggers are written directly so a test can place a
row in exactly the state it means to exercise.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow, TriggerRow
from enxame.db.repositories import RunRepository, TriggerRepository
from enxame.services.trigger_scheduler import run_due_schedules, sweep_orphan_runs

pytestmark = pytest.mark.integration

NOW = datetime(2026, 8, 13, 11, 0, 30, tzinfo=UTC)


async def make_agent(status: str = "active") -> uuid.UUID:
    async with get_session_factory()() as session:
        agent = AgentRow(
            name=f"ticker_{uuid.uuid4().hex[:10]}",
            objective="Summarise yesterday's orders.",
            status=status,
        )
        session.add(agent)
        await session.commit()
        return agent.id


async def make_due_trigger(agent_id: uuid.UUID) -> uuid.UUID:
    async with get_session_factory()() as session:
        trigger = TriggerRow(
            name="daily report",
            type="cron",
            agent_id=agent_id,
            input_template="Summarise yesterday.",
            cron_expression="0 8 * * *",
            timezone="America/Sao_Paulo",
            enabled=True,
            next_run_at=datetime(2026, 8, 13, 11, 0, tzinfo=UTC),
        )
        session.add(trigger)
        await session.commit()
        return trigger.id


async def test_two_overlapping_ticks_fire_a_due_trigger_once():
    agent_id = await make_agent()
    trigger_id = await make_due_trigger(agent_id)
    published: list[str] = []

    async def publish(run_id: str) -> None:
        published.append(run_id)

    async def tick() -> int:
        async with get_session_factory()() as session:
            return await run_due_schedules(session, publish=publish, now=NOW)

    # Genuinely concurrent, on two sessions and therefore two connections: the whole point is
    # what the *database* does when both statements are in flight, which a sequential pair
    # cannot exercise.
    first, second = await asyncio.gather(tick(), tick())

    assert sorted((first, second)) == [0, 1]
    assert len(published) == 1

    async with get_session_factory()() as session:
        trigger = await TriggerRepository(session).get(trigger_id)
        assert trigger is not None
        # Moved a whole day forward, so neither tick nor any later one finds it due again.
        assert trigger.next_run_at == datetime(2026, 8, 14, 11, 0, tzinfo=UTC)
        assert trigger.last_run_at is not None

        runs = (await RunRepository(session).list(agent_id)).rows
        assert len(runs) == 1
        assert runs[0].trigger_id == trigger_id
        assert runs[0].status == "pending"


async def test_a_second_tick_after_the_first_finds_nothing_due():
    agent_id = await make_agent()
    await make_due_trigger(agent_id)

    async def publish(run_id: str) -> None:
        return None

    async with get_session_factory()() as session:
        assert await run_due_schedules(session, publish=publish, now=NOW) == 1
    async with get_session_factory()() as session:
        assert await run_due_schedules(session, publish=publish, now=NOW) == 0


async def test_the_sweep_ends_a_run_whose_worker_never_came_back():
    agent_id = await make_agent()
    async with get_session_factory()() as session:
        stale = RunRow(
            agent_id=agent_id,
            input="a run whose worker was killed",
            status="running",
            started_at=datetime.now(UTC) - timedelta(hours=3),
        )
        session.add(stale)
        await session.commit()
        stale_id = stale.id

    async with get_session_factory()() as session:
        swept = await sweep_orphan_runs(session, now=datetime.now(UTC), soft_time_limit=600)
        assert swept >= 1

    async with get_session_factory()() as session:
        run = await RunRepository(session).get(stale_id)
        assert run is not None
        assert run.status == "failed"
        assert run.error == "worker_lost"
        assert run.finished_at is not None


async def test_the_sweep_leaves_a_run_that_is_still_within_its_time_limit():
    # The cutoff is two soft limits back precisely so that a run merely taking a long time is
    # not ended under the worker that is still writing to it.
    agent_id = await make_agent()
    async with get_session_factory()() as session:
        live = RunRow(
            agent_id=agent_id,
            input="a long but living run",
            status="running",
            started_at=datetime.now(UTC) - timedelta(minutes=5),
        )
        session.add(live)
        await session.commit()
        live_id = live.id

    async with get_session_factory()() as session:
        await sweep_orphan_runs(session, now=datetime.now(UTC), soft_time_limit=600)

    async with get_session_factory()() as session:
        run = await RunRepository(session).get(live_id)
        assert run is not None
        assert run.status == "running"
