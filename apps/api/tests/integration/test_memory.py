"""Memory against the database that enforces its two rules.

Eligibility is a ``WHERE`` clause and the lock is a conditional UPDATE, so both are claims
about Postgres rather than about Python. The second one cannot be shown with a double at all:
what is being tested is that two writers racing produce one winner, and a double produces
whatever it was written to produce.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow
from enxame.db.repositories import AgentRepository
from enxame.services.db_memory_store import DbMemoryStore

pytestmark = pytest.mark.integration


async def an_agent_and_run(
    *, status: str = "succeeded", memory_enabled: bool = True, output: str | None = "Delivered."
) -> tuple[uuid.UUID, uuid.UUID]:
    async with get_session_factory()() as session:
        agent = AgentRow(
            name=f"agent_{uuid.uuid4().hex[:10]}",
            objective="Answer questions about orders.",
            memory_enabled=memory_enabled,
        )
        session.add(agent)
        await session.flush()
        run = RunRow(
            agent_id=agent.id,
            status=status,
            input="where is order 42?",
            output=output,
        )
        session.add(run)
        await session.commit()
        return agent.id, run.id


async def read_agent(agent_id: uuid.UUID) -> AgentRow:
    async with get_session_factory()() as session:
        row = await session.get(AgentRow, agent_id)
        assert row is not None
        return row


def store() -> DbMemoryStore:
    return DbMemoryStore(get_session_factory())


async def test_a_successful_run_is_something_to_learn_from() -> None:
    agent_id, run_id = await an_agent_and_run()

    source = await store().source(str(run_id))

    assert source is not None
    assert source.agent_id == str(agent_id)
    assert source.run_input == "where is order 42?"
    assert source.run_output == "Delivered."
    assert source.summary is None
    assert source.summary_runs == 0


async def test_a_failed_run_teaches_nothing() -> None:
    """The eligibility rule of §5.3, and the reason it is a rule.

    A failed run's transcript is a record of what did not work. Folded into a summary that is
    read on every later call, it is how an agent learns to repeat a mistake — and the symptom
    is not a failed run, it is an agent that got worse.
    """
    _, run_id = await an_agent_and_run(status="failed", output=None)

    assert await store().source(str(run_id)) is None


async def test_an_agent_with_memory_switched_off_is_not_summarised() -> None:
    _, run_id = await an_agent_and_run(memory_enabled=False)

    assert await store().source(str(run_id)) is None


async def test_a_run_that_answered_nothing_is_not_worth_a_model_call() -> None:
    _, run_id = await an_agent_and_run(output="   ")

    assert await store().source(str(run_id)) is None


async def test_a_summary_is_stored_with_the_run_count_and_the_time() -> None:
    agent_id, _ = await an_agent_and_run()

    assert await store().save(str(agent_id), "The customer prefers email.", 0) is True

    stored = await read_agent(agent_id)
    assert stored.memory_summary == "The customer prefers email."
    # Incremented by the write itself, which is what makes the next writer's expectation
    # meaningful — a count nothing advanced would let every stale write through.
    assert stored.memory_summary_runs == 1
    assert stored.memory_updated_at is not None


async def test_a_stale_writer_is_refused_and_the_winners_summary_survives() -> None:
    """The optimistic lock, against the database that arbitrates it.

    Two summarisers read run count 0 and write seconds later. Unconditional, the second
    replaces a summary built from more runs than its own — a silent loss, with nothing
    anywhere reporting it and the agent simply forgetting what it had just learned.
    """
    agent_id, _ = await an_agent_and_run()
    memory = store()

    first = await memory.save(str(agent_id), "written by the winner", 0)
    second = await memory.save(str(agent_id), "written by the loser", 0)

    assert first is True
    assert second is False
    assert (await read_agent(agent_id)).memory_summary == "written by the winner"


async def test_the_loser_succeeds_once_it_reads_the_version_that_won() -> None:
    """Which is why a conflict is retried rather than reported: the retry is not a repeat."""
    agent_id, _ = await an_agent_and_run()
    memory = store()

    await memory.save(str(agent_id), "written by the winner", 0)
    retried = await memory.save(str(agent_id), "folded in afterwards", 1)

    assert retried is True
    assert (await read_agent(agent_id)).memory_summary == "folded in afterwards"


async def test_a_summary_written_for_an_agent_that_is_gone_is_simply_refused() -> None:
    assert await store().save(str(uuid.uuid4()), "nobody's memory", 0) is False


async def test_the_summarisers_cost_lands_on_the_run_that_caused_it() -> None:
    """§5.3: added to the source run rather than to a table of its own, so the monthly
    aggregate stays right with nothing extra to add up."""
    _, run_id = await an_agent_and_run()

    await store().charge(str(run_id), Decimal("0.0250"))
    await store().charge(str(run_id), Decimal("0.0250"))

    async with get_session_factory()() as session:
        cost = (
            await session.execute(select(RunRow.cost_cents).where(RunRow.id == run_id))
        ).scalar_one()

    # Added by the database rather than read and rewritten: the summariser runs after the run
    # is over, from another task, so a read-modify-write here would race with anything else
    # touching the row.
    assert Decimal(cost) == Decimal("0.0500")


async def test_the_memory_reaches_the_prompt_the_worker_builds() -> None:
    """The last mile, and the one nothing else covers.

    ``to_agent`` is what the worker builds a graph from. A column that is written correctly
    and never mapped is an agent that learns something and then never reads it — with every
    test on either side of the gap passing.
    """
    agent_id, _ = await an_agent_and_run()
    await store().save(str(agent_id), "The customer prefers email.", 0)

    async with get_session_factory()() as session:
        agent = await AgentRepository(session).get_domain(agent_id)

    assert agent is not None
    assert agent.memory_summary == "The customer prefers email."
    assert "The customer prefers email." in agent.system_prompt()
