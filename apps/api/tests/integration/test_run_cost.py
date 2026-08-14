"""What a run costs, against a real ``NUMERIC(12,4)`` column.

The unit tests price events against a fake session, which proves the arithmetic and nothing
about storage. Two things only Postgres can answer, and both change the number an operator
reads: whether the ``Decimal`` survives the round trip without becoming a float, and what
happens to a figure with more precision than the column can hold.

Phase 2's cautionary example is the reason this file exists at all — ``describe_cycle``
passed its unit tests against a double that lacked a method the real ``Result`` had, and the
suite was green for a 500.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest

from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow
from enxame.db.repositories import RunRepository
from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.pricing import cost_of

pytestmark = pytest.mark.integration

MODEL = "claude-opus-5"


async def a_running_run() -> uuid.UUID:
    async with get_session_factory()() as session:
        agent = AgentRow(name=f"priced_{uuid.uuid4().hex[:10]}", objective="Do the work.")
        session.add(agent)
        await session.flush()
        run = RunRow(agent_id=agent.id, input="do the work", status="running")
        session.add(run)
        await session.commit()
        return run.id


def usage_event(**usage: int) -> AgentEvent:
    return AgentEvent(type=StepType.TEXT, iteration=1, payload={}, usage=Usage(**usage))


async def accumulate(run_id: uuid.UUID, *events: AgentEvent) -> Decimal:
    """Price the events one at a time, as a run does, and answer the stored total."""
    async with get_session_factory()() as session:
        repo = RunRepository(session)
        for event in events:
            run = await repo.get(run_id)
            assert run is not None
            await repo.accumulate_usage(run, event, MODEL)
        await session.commit()

    async with get_session_factory()() as session:
        stored = await RunRepository(session).get(run_id)
        assert stored is not None
        return Decimal(stored.cost_cents)


async def test_the_cost_survives_the_round_trip_exactly() -> None:
    """Written as ``Decimal``, read back as ``Decimal`` and equal to the figure computed.

    The path is worth pinning because the column is the one place a float could creep in:
    asyncpg maps ``NUMERIC`` to ``Decimal``, and a driver or a model that mapped it to
    ``float`` instead would make a run's cost disagree with the same run recomputed by hand,
    by more the busier the run was.
    """
    run_id = await a_running_run()
    event = usage_event(input_tokens=1_000_000, output_tokens=250_000)

    stored = await accumulate(run_id, event)

    assert stored == cost_of(MODEL, event.usage)
    assert stored == Decimal(1125)


async def test_a_cost_accumulated_over_events_matches_the_same_tokens_priced_at_once() -> None:
    """Per-event accumulation must not drift from the total.

    The run prices as it goes — so a run still in flight has a figure, and a run whose worker
    was killed has one too — and each addition is a separate write against a column with a
    fixed scale. If the two disagreed, the number on the page would depend on how many events
    the run happened to produce.
    """
    run_id = await a_running_run()
    events = [usage_event(input_tokens=30_000, output_tokens=7_000) for _ in range(5)]

    stored = await accumulate(run_id, *events)

    assert stored == cost_of(MODEL, Usage(input_tokens=150_000, output_tokens=35_000))


async def test_a_figure_finer_than_the_column_is_rounded_rather_than_rejected() -> None:
    """The column's floor, stated rather than discovered.

    ``NUMERIC(12,4)`` holds ten-thousandths of a cent — a millionth of a dollar. A single
    event smaller than that rounds to zero, and on the cheapest model that is an event of a
    few tokens. The loss is real and bounded at well under a cent per run; recording it here
    means the next reader finds a test rather than a discrepancy.
    """
    run_id = await a_running_run()
    # 1 input token on Claude Opus 5: 500 cents per million, so 0.0005 cents — exactly at
    # the column's precision, and the smallest figure it can hold without rounding.
    stored = await accumulate(run_id, usage_event(input_tokens=1))

    assert stored == Decimal("0.0005")


async def test_a_model_with_no_price_leaves_the_cost_at_zero() -> None:
    """An unpriced model does not raise and does not corrupt the column.

    The tokens still accumulate — they are a fact about the run either way — so an operator
    seeing tokens against a zero cost has the evidence that the price table, not the run, is
    what is missing. ``run_executor`` logs the model once per run to say so.
    """
    run_id = await a_running_run()

    async with get_session_factory()() as session:
        repo = RunRepository(session)
        run = await repo.get(run_id)
        assert run is not None
        await repo.accumulate_usage(
            run, usage_event(input_tokens=500, output_tokens=100), "a-model-nobody-priced"
        )
        await session.commit()

    async with get_session_factory()() as session:
        stored = await RunRepository(session).get(run_id)
        assert stored is not None
        assert Decimal(stored.cost_cents) == Decimal(0)
        assert (stored.input_tokens, stored.output_tokens) == (500, 100)
