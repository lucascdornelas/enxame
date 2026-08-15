"""Chaining: the graph walk, and one test per guard.

The guards are the whole subject. A chain is the only thing in this system an agent starts by
itself, with nothing external mediating — so everything that stops one running for ever is
here, and in this phase ``MAX_CHAIN_DEPTH`` is the only thing there is: the monthly cost
ceiling the design treats as the final barrier belongs to Phase 4.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Select

from enxame.db.models import AgentRow, RunRow, TriggerRow
from enxame.services.chaining import (
    CHAIN_DEPTH_EXCEEDED,
    describe_cycle,
    fire_completion_triggers,
)

SOURCE_AGENT = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
TARGET_AGENT = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a2")
THIRD_AGENT = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a3")
RUN_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000d1")
CHILD_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000d2")


def make_agent_row(agent_id: uuid.UUID, status: str = "active") -> AgentRow:
    row = AgentRow(
        id=agent_id,
        name="notifier",
        objective="Tell somebody.",
        guidance=None,
        provider="google",
        model="gemini-3.5-flash",
        provider_params={},
        max_iterations=15,
        status=status,
        paused_reason=None,
        tools=[],
    )
    row.created_at = datetime(2026, 8, 13, tzinfo=UTC)
    return row


def make_run_row(**overrides: Any) -> RunRow:
    fields: dict[str, Any] = {
        "id": RUN_ID,
        "agent_id": SOURCE_AGENT,
        "status": "succeeded",
        "input": "summarise yesterday",
        "output": "there were three late orders",
        "error": None,
        "chain_depth": 0,
    }
    return RunRow(**(fields | overrides))


def make_link(**overrides: Any) -> TriggerRow:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": "then notify",
        "type": "agent_completion",
        "agent_id": TARGET_AGENT,
        "source_agent_id": SOURCE_AGENT,
        "on_status": ["succeeded"],
        "input_template": "The previous agent said: {{ source.output }}",
        "enabled": True,
    }
    return TriggerRow(**(fields | overrides))


class FakeResult:
    def __init__(self, rows: list[Any] | None = None, rowcount: int = 0) -> None:
        self._rows = rows or []
        self.rowcount = rowcount

    def scalars(self) -> FakeResult:
        return self

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def one(self) -> Any:
        return self._rows[0]

    def __iter__(self) -> Any:
        return iter(self._rows)


class FakeSession:
    def __init__(
        self,
        *,
        run: RunRow | None = None,
        links: list[TriggerRow] | None = None,
        agent: AgentRow | None = None,
        edges: list[tuple[uuid.UUID, uuid.UUID]] | None = None,
        names: list[tuple[uuid.UUID, str]] | None = None,
    ) -> None:
        self.run = run
        self._links = links or []
        self.agent = agent or make_agent_row(TARGET_AGENT)
        self._edges = edges or []
        self._names = names or []
        self.added: list[Any] = []
        self.steps: list[Any] = []
        self.calls: list[str] = []

    async def execute(self, statement: Any) -> FakeResult:
        assert isinstance(statement, Select)
        columns = statement.column_descriptions
        if len(columns) == 2:
            if columns[0]["entity"] is AgentRow:
                return FakeResult(list(self._names))
            return FakeResult(list(self._edges))
        self.calls.append("select_links")
        return FakeResult(list(self._links))

    async def scalars(self, statement: Any) -> FakeResult:
        self.calls.append("add_step")
        step = statement.compile().params
        self.steps.append(step)
        return FakeResult([step])

    async def get(self, entity: Any, identity: Any, **_: Any) -> Any:
        return self.run if entity is RunRow else self.agent

    def add(self, row: Any) -> None:
        row.id = CHILD_ID
        self.added.append(row)

    async def flush(self) -> None:
        self.calls.append("flush")

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")


def publisher(session: FakeSession) -> Any:
    async def publish(run_id: str) -> None:
        session.calls.append("publish")

    return publish


async def test_a_finished_run_starts_the_agent_that_listens_for_it():
    session = FakeSession(run=make_run_row(), links=[make_link()])

    fired = await fire_completion_triggers(
        session, RUN_ID, publish=publisher(session), max_chain_depth=5
    )

    assert fired == 1
    (child,) = session.added
    assert child.input == "The previous agent said: there were three late orders"
    assert child.agent_id == TARGET_AGENT
    # The two columns that make the chain auditable end to end. Without ``parent_run_id`` a
    # pipeline of five links is five loose runs in a list.
    assert child.parent_run_id == RUN_ID
    assert child.chain_depth == 1


async def test_the_link_is_keyed_on_the_source_run_so_a_redelivery_makes_one():
    # ``task_acks_late`` means this task comes back if its worker dies, and a second delivery
    # would otherwise create a second link per trigger. The index already exists; the key is
    # what makes it apply here.
    session = FakeSession(run=make_run_row(), links=[make_link()])

    await fire_completion_triggers(session, RUN_ID, publish=publisher(session), max_chain_depth=5)

    (child,) = session.added
    assert child.idempotency_key == str(RUN_ID)


async def test_a_run_with_nothing_listening_does_nothing():
    session = FakeSession(run=make_run_row(), links=[])

    assert (
        await fire_completion_triggers(
            session, RUN_ID, publish=publisher(session), max_chain_depth=5
        )
        == 0
    )
    assert session.added == []


async def test_the_chain_stops_at_the_depth_limit_without_failing_the_run():
    # The run itself succeeded. What did not happen is the next link, and saying so on the
    # run's own timeline is the only place somebody asking "why did the pipeline stop?" will
    # look.
    run = make_run_row(chain_depth=5)
    session = FakeSession(run=run, links=[make_link()])

    fired = await fire_completion_triggers(
        session, RUN_ID, publish=publisher(session), max_chain_depth=5
    )

    assert fired == 0
    assert session.added == []
    assert run.status == "succeeded"
    (step,) = session.steps
    assert step["payload"]["code"] == CHAIN_DEPTH_EXCEEDED
    assert step["payload"]["max_chain_depth"] == 5


async def test_a_run_at_the_limit_with_nothing_listening_gets_no_warning():
    # Otherwise every run of an agent deep in a chain carries a note about a chain that does
    # not exist.
    session = FakeSession(run=make_run_row(chain_depth=5), links=[])

    await fire_completion_triggers(session, RUN_ID, publish=publisher(session), max_chain_depth=5)

    assert session.steps == []


async def test_a_link_into_a_paused_agent_is_recorded_rather_than_skipped():
    # Silencing the link hides the broken pipeline. A failed run in the chain is visible in
    # the same list as every other run, which is where somebody will be looking.
    session = FakeSession(
        run=make_run_row(),
        links=[make_link()],
        agent=make_agent_row(TARGET_AGENT, status="paused"),
    )

    await fire_completion_triggers(session, RUN_ID, publish=publisher(session), max_chain_depth=5)

    (child,) = session.added
    assert child.status == "failed"
    assert child.error == "agent_paused"
    assert child.parent_run_id == RUN_ID
    # Recorded, not queued: there is nothing for a worker to do with a failed run.
    assert "publish" not in session.calls


async def test_a_run_that_has_not_finished_is_not_chained_from():
    # Chaining off a run still in flight would hand the next agent an output that does not
    # exist yet.
    session = FakeSession(run=make_run_row(status="running"), links=[make_link()])

    assert (
        await fire_completion_triggers(
            session, RUN_ID, publish=publisher(session), max_chain_depth=5
        )
        == 0
    )


async def test_a_deleted_source_run_is_survivable():
    session = FakeSession(run=None)

    assert (
        await fire_completion_triggers(
            session, RUN_ID, publish=publisher(session), max_chain_depth=5
        )
        == 0
    )


async def test_the_template_can_read_the_failure_it_is_chained_from():
    # Chaining from a failure is a supported case — an error-notification agent has nothing
    # else to say — so ``on_status`` naming ``failed`` has to be expressible and ``error``
    # has to be readable.
    session = FakeSession(
        run=make_run_row(status="failed", output=None, error="the tool returned 500"),
        links=[make_link(on_status=["failed"], input_template="It broke: {{ source.error }}")],
    )

    await fire_completion_triggers(session, RUN_ID, publish=publisher(session), max_chain_depth=5)

    (child,) = session.added
    assert child.input == "It broke: the tool returned 500"


async def test_a_self_triggering_agent_is_reported_as_a_loop():
    session = FakeSession(names=[(SOURCE_AGENT, "reprocessor")])

    warning = await describe_cycle(session, source_agent_id=SOURCE_AGENT, agent_id=SOURCE_AGENT)

    assert warning is not None
    assert "reprocessor" in warning


async def test_a_loop_through_a_third_agent_is_reported_with_its_path():
    # target → third → source already exists; adding source → target closes it.
    session = FakeSession(
        edges=[(TARGET_AGENT, THIRD_AGENT), (THIRD_AGENT, SOURCE_AGENT)],
        names=[(SOURCE_AGENT, "one"), (TARGET_AGENT, "two"), (THIRD_AGENT, "three")],
    )

    warning = await describe_cycle(session, source_agent_id=SOURCE_AGENT, agent_id=TARGET_AGENT)

    assert warning is not None
    assert "one → two → three → one" in warning


async def test_a_chain_that_does_not_come_back_is_not_a_loop():
    session = FakeSession(edges=[(TARGET_AGENT, THIRD_AGENT)])

    assert (
        await describe_cycle(session, source_agent_id=SOURCE_AGENT, agent_id=TARGET_AGENT) is None
    )
