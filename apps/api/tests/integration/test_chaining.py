"""Chaining against a real Postgres — the redelivery claim.

The guards are covered against doubles in ``tests/unit/test_chaining.py``. What is left here
is the one that depends on the database: ``fire_completion_triggers`` runs with
``task_acks_late``, so a worker killed at the wrong moment gets the task back — and a second
delivery must produce the same link rather than a second one. Nothing in the code prevents
that; the unique index on ``(trigger_id, idempotency_key)`` does, with the source run's id as
the key.
"""

from __future__ import annotations

import uuid

import pytest

from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow, TriggerRow
from enxame.db.repositories import RunRepository
from enxame.services.chaining import describe_cycle, fire_completion_triggers

pytestmark = pytest.mark.integration


async def make_chain(target_status: str = "active") -> tuple[uuid.UUID, uuid.UUID]:
    """A finished run, and a trigger listening for it. Answers the run and the target agent."""
    async with get_session_factory()() as session:
        source = AgentRow(name=f"first_{uuid.uuid4().hex[:10]}", objective="Do the work.")
        target = AgentRow(
            name=f"second_{uuid.uuid4().hex[:10]}",
            objective="Tell somebody about it.",
            status=target_status,
        )
        session.add_all([source, target])
        await session.flush()
        session.add(
            TriggerRow(
                name="then notify",
                type="agent_completion",
                agent_id=target.id,
                source_agent_id=source.id,
                on_status=["succeeded"],
                input_template="The previous agent said: {{ source.output }}",
                enabled=True,
            )
        )
        run = RunRow(
            agent_id=source.id,
            input="do the work",
            status="succeeded",
            output="it is done",
        )
        session.add(run)
        await session.commit()
        return run.id, target.id


async def follow(run_id: uuid.UUID, published: list[str], *, max_chain_depth: int = 5) -> int:
    async def publish(child_id: str) -> None:
        published.append(child_id)

    async with get_session_factory()() as session:
        return await fire_completion_triggers(
            session, run_id, publish=publish, max_chain_depth=max_chain_depth
        )


async def test_a_finished_run_starts_the_agent_that_listens_for_it() -> None:
    run_id, target_id = await make_chain()
    published: list[str] = []

    assert await follow(run_id, published) == 1

    async with get_session_factory()() as session:
        runs = (await RunRepository(session).list(target_id)).rows
    (child,) = runs
    assert child.input == "The previous agent said: it is done"
    assert child.parent_run_id == run_id
    assert child.chain_depth == 1
    assert published == [str(child.id)]


async def test_a_redelivered_task_produces_the_same_link_and_not_a_second_one() -> None:
    run_id, target_id = await make_chain()
    published: list[str] = []

    first = await follow(run_id, published)
    second = await follow(run_id, published)

    assert (first, second) == (1, 0)
    async with get_session_factory()() as session:
        runs = (await RunRepository(session).list(target_id)).rows
    assert len(runs) == 1
    # And the second delivery does not re-queue the link either: the run it found already
    # belongs to a worker.
    assert len(published) == 1


async def test_the_chain_stops_at_the_limit_and_says_so_on_the_run() -> None:
    run_id, target_id = await make_chain()
    async with get_session_factory()() as session:
        run = await RunRepository(session).get(run_id)
        assert run is not None
        run.chain_depth = 5
        await session.commit()

    published: list[str] = []
    assert await follow(run_id, published, max_chain_depth=5) == 0

    async with get_session_factory()() as session:
        steps = await RunRepository(session).list_steps(run_id)
        runs = (await RunRepository(session).list(target_id)).rows

    assert runs == []
    (note,) = steps
    assert note.payload["code"] == "chain_depth_exceeded"


async def test_a_link_into_a_paused_agent_is_visible_as_a_failed_run() -> None:
    run_id, target_id = await make_chain(target_status="paused")
    published: list[str] = []

    await follow(run_id, published)

    async with get_session_factory()() as session:
        runs = (await RunRepository(session).list(target_id)).rows
    (child,) = runs
    assert child.status == "failed"
    assert child.error == "agent_paused"
    assert child.parent_run_id == run_id
    assert published == []


async def test_a_cycle_is_described_against_a_real_result_set() -> None:
    """The unit tests for this run against a session double, and one of them lied.

    ``_names`` built its mapping with ``dict(result)``, which the double answered by
    iterating — while a real SQLAlchemy ``Result`` has a ``keys()`` method, so ``dict()``
    takes its *mapping* path and raises ``'ChunkedIteratorResult' object is not
    subscriptable``. It reached the running stack as a 500 on registering a trigger. This
    test is here so the double cannot answer for the database again.
    """
    async with get_session_factory()() as session:
        first = AgentRow(name=f"one_{uuid.uuid4().hex[:10]}", objective="Start.")
        second = AgentRow(name=f"two_{uuid.uuid4().hex[:10]}", objective="Answer.")
        session.add_all([first, second])
        await session.flush()
        session.add(
            TriggerRow(
                name="onwards",
                type="agent_completion",
                agent_id=second.id,
                source_agent_id=first.id,
                on_status=["succeeded"],
                input_template="{{ source.output }}",
                enabled=True,
            )
        )
        await session.commit()
        first_id, second_id, first_name = first.id, second.id, first.name

    async with get_session_factory()() as session:
        # second → first would close the loop the trigger above opened.
        warning = await describe_cycle(session, source_agent_id=second_id, agent_id=first_id)

    assert warning is not None
    assert first_name in warning


async def test_a_link_that_closes_no_loop_is_described_as_none() -> None:
    async with get_session_factory()() as session:
        first = AgentRow(name=f"one_{uuid.uuid4().hex[:10]}", objective="Start.")
        second = AgentRow(name=f"two_{uuid.uuid4().hex[:10]}", objective="Answer.")
        session.add_all([first, second])
        await session.commit()
        first_id, second_id = first.id, second.id

    async with get_session_factory()() as session:
        assert await describe_cycle(session, source_agent_id=first_id, agent_id=second_id) is None
