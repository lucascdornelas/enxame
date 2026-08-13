"""The step reader against a real Postgres — the isolation, and where it is enforced.

The unit tests drive ``TransformExecutor`` over a double keyed by ``(run_id, ordinal)``,
which asserts that the executor *asks* the right question. Whether the database *answers*
only that question is a claim about the SQL, and a double cannot make it: a fake keyed by
the pair agrees with a query keyed on the pair and with a query keyed on the ordinal alone.

Phase 2 has the cautionary example. ``describe_cycle`` passed its unit tests over a session
double that had no ``keys()``, and the real ``Result`` did — a 500 the whole suite was green
for. So the boundary that keeps one run from reading another's history is asserted here,
against the thing that enforces it.
"""

from __future__ import annotations

import uuid

import pytest

from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow, RunStepRow
from enxame.services.db_step_reader import DbStepReader

pytestmark = pytest.mark.integration


async def two_runs_each_with_a_step() -> tuple[uuid.UUID, uuid.UUID]:
    """Two runs of one agent, each carrying a step at the same ordinal.

    The same ordinal in both is the point: ordinals are per run and start again, so an
    ordinal on its own identifies a step in every run at once.
    """
    async with get_session_factory()() as session:
        agent = AgentRow(name=f"reader_{uuid.uuid4().hex[:10]}", objective="Do the work.")
        session.add(agent)
        await session.flush()

        first = RunRow(agent_id=agent.id, input="one", status="running")
        second = RunRow(agent_id=agent.id, input="two", status="running")
        session.add_all([first, second])
        await session.flush()

        session.add_all(
            [
                RunStepRow(
                    run_id=first.id,
                    ordinal=3,
                    iteration=1,
                    type="tool_result",
                    payload={"tool_use_id": "c1", "is_error": False, "content": '{"orders": [1]}'},
                ),
                RunStepRow(
                    run_id=second.id,
                    ordinal=3,
                    iteration=1,
                    type="tool_result",
                    payload={"tool_use_id": "c2", "is_error": False, "content": '{"orders": [9]}'},
                ),
            ]
        )
        await session.commit()
        return first.id, second.id


async def test_a_step_is_read_by_run_and_ordinal_together() -> None:
    """Each run gets its own step 3, and never the other's."""
    first, second = await two_runs_each_with_a_step()
    reader = DbStepReader(get_session_factory())

    assert await reader.payload_at(str(first), 3) == {
        "tool_use_id": "c1",
        "is_error": False,
        "content": '{"orders": [1]}',
    }
    assert await reader.payload_at(str(second), 3) == {
        "tool_use_id": "c2",
        "is_error": False,
        "content": '{"orders": [9]}',
    }


async def test_an_ordinal_that_belongs_to_another_run_is_not_found() -> None:
    """The boundary of §4.2.3, asserted against the ``WHERE`` that enforces it.

    A run with no step 9 must answer nothing even though other runs have one — otherwise a
    ``transform`` could read the history of a run it is not part of.
    """
    first, second = await two_runs_each_with_a_step()
    reader = DbStepReader(get_session_factory())

    async with get_session_factory()() as session:
        session.add(
            RunStepRow(
                run_id=second, ordinal=9, iteration=2, type="text", payload={"text": "secret"}
            )
        )
        await session.commit()

    assert await reader.payload_at(str(second), 9) == {"text": "secret"}
    assert await reader.payload_at(str(first), 9) is None


async def test_an_unknown_run_answers_nothing_rather_than_raising() -> None:
    """A transform reports; it does not raise (invariant I1), and neither may its reader."""
    reader = DbStepReader(get_session_factory())

    assert await reader.payload_at(str(uuid.uuid4()), 1) is None


async def test_a_run_id_that_is_not_a_uuid_answers_nothing() -> None:
    """Our bug if it ever happens, and still not a reason to end a run.

    The ordinal comes from the model and the id from this process, so a malformed id would
    mean something upstream is wrong — but surfacing it as a crashed run tells the operator
    less than a tool result saying the step was not found.
    """
    reader = DbStepReader(get_session_factory())

    assert await reader.payload_at("not-a-uuid", 1) is None
