"""Tests for the store the worker writes a run through.

What a fake session can prove and what it cannot is the whole design of this module. It
cannot prove anything about PostgreSQL: that two claims race and exactly one wins, that a
statement in an aborted transaction fails until the transaction is rolled back — those are
the database's behaviour, and a double asserting them would report a guarantee it invented.
It can prove what this module does with the session it is given, which is where every
defect below lived: the order the calls go out in, whether a row that is not there becomes
a clean ``LookupError`` or an ``AttributeError`` three frames down, whether a status reaches
a text column as text.

The rows are real declarative instances, unattached to any session — the same shape the
repository mutates in production — so an assertion about ``run.status`` reads the column
the repository actually wrote.
"""

from __future__ import annotations

import inspect
import uuid
from typing import Any

import pytest
from structlog.testing import capture_logs

from enxame.db.models import AgentRow, RunRow, RunStepRow
from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.models import RunStatus
from enxame.domain.pricing import cost_of
from enxame.services.db_run_store import DbRunStore
from enxame.services.run_executor import RunStore

RUN_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b2")

# The ordinal the fake INSERT reports back. Any number but 1, so that a store returning
# something it worked out for itself cannot agree with it.
STORED_ORDINAL = 7
# The key the fake INSERT assigns. Fixed rather than random so a test can name it.
STORED_STEP_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c3")


class FakeResult:
    def __init__(self, rowcount: int = 1, row: Any = None) -> None:
        self.rowcount = rowcount
        self._row = row

    def one(self) -> Any:
        return self._row


class FakeSession:
    """An ``AsyncSession`` that answers from a dict of rows and records what it was asked.

    ``calls`` is the point of it: the ordering guarantees this module makes — rollback
    before the terminal write, a commit after every write — are invisible in the return
    values and readable here.
    """

    def __init__(self, rows: dict[uuid.UUID, Any] | None = None, rowcount: int = 1) -> None:
        self.rows = rows or {}
        self.rowcount = rowcount
        self.calls: list[str] = []
        self.statements: list[Any] = []

    async def get(self, model: Any, primary_key: Any, **_: Any) -> Any:
        self.calls.append("get")
        return self.rows.get(primary_key)

    async def execute(self, statement: Any) -> FakeResult:
        self.calls.append("execute")
        self.statements.append(statement)
        return FakeResult(rowcount=self.rowcount)

    async def scalars(self, statement: Any) -> FakeResult:
        self.calls.append("scalars")
        self.statements.append(statement)
        # Not ordinal 1: this is the number the INSERT computed, and a store that answered
        # with a count of its own would agree with 1 on the first step of every run.
        return FakeResult(
            row=RunStepRow(
                id=STORED_STEP_ID,
                run_id=RUN_ID,
                ordinal=STORED_ORDINAL,
                iteration=1,
                type="text",
            )
        )

    async def flush(self) -> None:
        self.calls.append("flush")

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")


def make_run_row(**overrides: Any) -> RunRow:
    fields: dict[str, Any] = {
        "id": RUN_ID,
        "agent_id": AGENT_ID,
        "status": "running",
        "input": "where is order 42?",
        "iterations": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
    }
    fields.update(overrides)
    return RunRow(**fields)


def make_agent_row(**overrides: Any) -> AgentRow:
    fields: dict[str, Any] = {
        "id": AGENT_ID,
        "name": "support",
        "objective": "Answer questions about orders.",
        "provider": "anthropic",
        "model": "claude-opus-5",
        "provider_params": {},
        "max_iterations": 8,
        "status": "active",
        "tools": [],
    }
    fields.update(overrides)
    return AgentRow(**fields)


def make_store(**kwargs: Any) -> tuple[DbRunStore, FakeSession]:
    session = FakeSession(**kwargs)
    return DbRunStore(session), session  # type: ignore[arg-type]


def loaded_store(**kwargs: Any) -> tuple[DbRunStore, FakeSession]:
    return make_store(rows={RUN_ID: make_run_row(), AGENT_ID: make_agent_row()}, **kwargs)


def sample_event() -> AgentEvent:
    return AgentEvent(
        type=StepType.TEXT,
        iteration=3,
        payload={"text": "Let me look that up."},
        usage=Usage(input_tokens=10, output_tokens=5, cache_read_tokens=2),
    )


# Derived from the protocol rather than listed, so a method added to the executor's port
# is checked here the day it is added rather than the day a worker fails on it.
PORT_METHODS = sorted(
    name for name, value in vars(RunStore).items() if not name.startswith("_") and callable(value)
)


def _shape(method: Any) -> list[tuple[str, Any, Any]]:
    """A method's parameters by name, kind and default — everything a caller depends on."""
    return [(p.name, p.kind, p.default) for p in inspect.signature(method).parameters.values()]


def test_the_store_satisfies_the_executors_port() -> None:
    """Structural conformance, which nothing else in the system checks.

    ``RunExecutor`` is typed against ``RunStore`` and never imports ``DbRunStore``, and
    there is no type checker in this project's dependencies — so a method renamed on one
    side and not the other is caught by nothing until a worker raises ``AttributeError``
    mid-run.
    """
    store, _ = make_store()

    assert isinstance(store, RunStore)
    assert len(PORT_METHODS) == 5


@pytest.mark.parametrize("name", PORT_METHODS)
def test_every_port_method_takes_what_the_executor_passes(name: str) -> None:
    """``isinstance`` on a protocol only asks whether the attribute exists.

    A ``claim`` that took the run id under another name, or an ``add_step`` that still
    wanted the ordinal the database now assigns for itself, passes that check and fails on
    the first call. Parameters are compared by name, kind and default rather than by
    annotation: both sides defer their annotations to strings, and comparing text would
    fail on a spelling of ``str | None`` rather than on a real difference.
    """

    assert _shape(getattr(DbRunStore, name)) == _shape(getattr(RunStore, name))
    assert inspect.iscoroutinefunction(getattr(DbRunStore, name))


async def test_load_returns_the_agent_and_the_stored_input() -> None:
    store, _ = loaded_store()

    agent, user_input = await store.load(str(RUN_ID))

    assert agent.id == str(AGENT_ID)
    assert agent.name == "support"
    assert user_input == "where is order 42?"


async def test_load_reports_a_missing_run_in_english() -> None:
    """The message reaches the run's ``error`` column and the worker's log; both are read."""
    store, _ = make_store()

    with pytest.raises(LookupError, match=f"run not found: {RUN_ID}"):
        await store.load(str(RUN_ID))


async def test_load_reports_a_missing_agent_in_english() -> None:
    store, _ = make_store(rows={RUN_ID: make_run_row()})

    with pytest.raises(LookupError, match=f"agent not found: {AGENT_ID}"):
        await store.load(str(RUN_ID))


async def test_claim_reports_the_row_the_database_updated() -> None:
    store, _ = make_store(rowcount=1)

    assert await store.claim(str(RUN_ID)) is True


async def test_claim_reports_a_run_it_did_not_win() -> None:
    """Nothing was updated, so this delivery is not the one executing the run."""
    store, _ = make_store(rowcount=0)

    assert await store.claim(str(RUN_ID)) is False


async def test_a_lost_claim_still_closes_its_transaction() -> None:
    """The statement ran; SQLAlchemy begins a transaction on the first one either way.

    Left open, the connection is held for the length of whatever the worker does next —
    which, for a refused delivery, is return.
    """
    store, session = make_store(rowcount=0)

    await store.claim(str(RUN_ID))

    assert session.calls[-1] == "commit"


async def test_add_step_appends_the_event_and_commits_it() -> None:
    """One call, and the ordinal is the database's: nothing here reads a maximum first."""
    store, session = loaded_store()

    await store.add_step(str(RUN_ID), sample_event())

    assert session.calls == ["get", "scalars", "commit"]


async def test_add_step_answers_the_ordinal_and_the_key_the_insert_assigned() -> None:
    """Both numbers the executor stamps onto the event it publishes.

    The ordinal is the SSE stream's deduplication key: that stream subscribes to the live bus
    before it reads the stored history, so a step can reach it from both sides, and only the
    ordinal the INSERT computed identifies the two as one step. Discarding the returned row
    here — which the protocol used to — leaves the reader counting for itself, and a count
    diverges from the maximum for ever after one rejected insert or one deleted row.

    The key is what a delegation's children are written under. It is assigned by the same
    statement, so there is no moment in between at which the caller could go and read it.
    """
    store, _ = loaded_store()

    assert await store.add_step(str(RUN_ID), sample_event()) == (STORED_ORDINAL, STORED_STEP_ID)


async def test_a_nested_step_is_written_under_the_parent_it_was_given() -> None:
    """Read off the compiled statement rather than off a row, because the row a fake session
    hands back is the fake's and would agree with anything."""
    parent = uuid.UUID("0192f0c0-0000-7000-8000-0000000000d4")
    store, session = loaded_store()

    await store.add_step(str(RUN_ID), sample_event(), parent)

    assert session.statements[-1].compile().params["parent_step_id"] == parent


async def test_a_step_of_the_run_s_own_agent_is_written_under_nobody() -> None:
    """The other half: a parent on every step would nest the run under itself."""
    store, session = loaded_store()

    await store.add_step(str(RUN_ID), sample_event())

    assert session.statements[-1].compile().params["parent_step_id"] is None


async def test_accumulate_usage_adds_the_events_tokens() -> None:
    row = make_run_row()
    store, session = make_store(rows={RUN_ID: row})

    await store.accumulate_usage(str(RUN_ID), sample_event(), "claude-opus-5")

    assert (row.input_tokens, row.output_tokens, row.cache_read_tokens) == (10, 5, 2)
    assert row.iterations == 3
    assert session.calls[-1] == "commit"
    # Priced as it goes, so a run still in flight — or one whose worker was killed before
    # any terminal write — already has a cost worth reading. ``cost_cents`` starts as
    # ``None`` on a row the INSERT has not touched, which is the case this row reproduces.
    assert row.cost_cents == cost_of("claude-opus-5", sample_event().usage)


async def test_accumulate_usage_reports_a_missing_run_rather_than_dereferencing_it() -> None:
    """``RunRepository.get`` answers ``RunRow | None`` and the repository takes ``RunRow``.

    Handed straight through, a run deleted while it was executing surfaces as an
    ``AttributeError`` about ``input_tokens`` from inside the data layer — a stack trace
    that names neither the run nor what was wrong with it.
    """
    store, _ = make_store()

    with pytest.raises(LookupError, match="run not found"):
        await store.accumulate_usage(str(RUN_ID), sample_event(), "claude-opus-5")


async def test_finish_rolls_the_session_back_before_touching_the_run() -> None:
    """The terminal write runs on the path where the transaction may already be aborted.

    ``finish`` is called from the executor's ``finally``, and the failure that sent it
    there can be a database error — after which PostgreSQL rejects every statement in the
    transaction until it is rolled back. Without this the write raises
    ``PendingRollbackError`` and the run stays ``running``: exactly the invariant the
    ``finally`` exists to uphold, broken by the code meant to uphold it. It costs nothing
    on the ordinary path, because every other method here commits and there is no work in
    flight left to discard.
    """
    store, session = loaded_store()

    await store.finish(str(RUN_ID), RunStatus.SUCCEEDED, output="It was delivered.")

    assert session.calls[0] == "rollback"
    assert session.calls == ["rollback", "get", "execute", "commit"]


async def test_finish_writes_the_terminal_state() -> None:
    """Asserted on the statement rather than on a mutated row, because a statement is what
    this now issues — and because the clause below is the part worth pinning."""
    store, session = make_store(rows={RUN_ID: make_run_row()})

    await store.finish(str(RUN_ID), RunStatus.FAILED, error="RuntimeError: the provider hung up")

    params = session.statements[-1].compile().params
    assert params["status"] == "failed"
    assert params["error"] == "RuntimeError: the provider hung up"
    assert params["output"] is None
    assert params["finished_at"] is not None


async def test_finish_refuses_to_overwrite_a_run_that_already_ended() -> None:
    """The guard, asserted in the statement itself.

    A double answering ``rowcount`` from a flag of its own evaluates no clause at all, so a
    test that only drove the return value would pass with the ``WHERE`` deleted — which is
    the mutant the Phase 4 build caught in the cancellation and the reason this asserts on
    the SQL. What the clause protects is a cancellation: the API writes ``cancelled`` and
    revokes the task, and the killed worker's ``finally`` arrives here afterwards.
    """
    store, session = make_store(rows={RUN_ID: make_run_row()})

    await store.finish(str(RUN_ID), RunStatus.FAILED, error="the run ended without an outcome")

    where = " ".join(str(session.statements[-1]).split())
    assert "WHERE" in where
    assert "status IN" in where


async def test_finish_says_so_when_the_run_had_already_ended() -> None:
    """``rowcount`` of zero is an ordinary outcome — a cancellation got there first — and it
    is worth one line, because the alternative reading of silence is a run finishing twice."""
    store, _ = make_store(rows={RUN_ID: make_run_row()}, rowcount=0)

    with capture_logs() as logs:
        await store.finish(str(RUN_ID), RunStatus.FAILED, error="the run ended without an outcome")

    assert [entry["event"] for entry in logs] == ["run.finish_declined"]


async def test_finish_records_the_status_as_plain_text() -> None:
    """``status`` is a text column, and ``RunStatus`` is a ``str`` only while it derives
    from one — the day it stops, the column would read ``RunStatus.SUCCEEDED``."""
    store, session = make_store(rows={RUN_ID: make_run_row()})

    await store.finish(str(RUN_ID), RunStatus.SUCCEEDED, output="done")

    status = session.statements[-1].compile().params["status"]
    assert status == "succeeded"
    assert type(status) is str


async def test_finish_on_a_run_that_is_gone_does_not_raise() -> None:
    """The one method that tolerates a missing row, because of where it is called from.

    Raising here would replace the exception that sent the executor into its ``finally``
    with a second one about a row nothing can write to anyway — the operator loses the
    real failure and gains a ``LookupError``.
    """
    store, session = make_store()

    with capture_logs() as logs:
        await store.finish(str(RUN_ID), RunStatus.FAILED, error="the provider hung up")

    assert [entry["event"] for entry in logs] == ["run.finish_without_row"]
    assert "commit" not in session.calls
