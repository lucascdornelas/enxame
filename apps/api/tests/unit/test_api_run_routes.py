"""Tests for the run routes, and above all for the stream.

The two read handlers are driven the way ``test_api_agent_routes`` drives its own, against
a session that is a double. The stream is not a request in the same sense — it is an async
generator that outlives the handler and merges two sources — so it is driven directly, with
a bus that hands over scripted events and readers that answer for the database. Everything
that can go wrong with it is a matter of *order*: a subscription opened too late loses
events, one opened early enough duplicates them, and a terminal check in the wrong place
leaves the client waiting on a frame nobody will ever publish. None of that needs a server,
a Redis or a Postgres, and all of it is what the integration suite would be too coarse to
localise anyway.

Two things here are deliberately driven through raw ASGI rather than an HTTP client: the
client disconnect, which no client can be made to perform mid-stream, and the teardown that
follows it. What is left to ``tests/integration`` is everything about the real bus and the
real database — that a published event actually reaches a subscriber, and that the ordinals
the INSERT computes are the ones this stream deduplicates on.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import ModuleType
from typing import Any, Self

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select, Update
from structlog.testing import capture_logs

from enxame.api import main
from enxame.api.deps import get_bus, get_session
from enxame.api.pagination import encode_cursor
from enxame.api.routes import runs as routes
from enxame.api.schemas import RunStatusOut, RunStepOut
from enxame.config import get_settings
from enxame.db.models import RunRow, RunStepRow
from enxame.domain.events import AgentEvent, StepType

RUN_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c1")
AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c2")

# A stream that does not end is the defect half this file is about, so every collection is
# bounded. Short, because nothing here waits on a clock: the bus double answers at once.
STREAM_DEADLINE = 2.0


# --- Rows and frames ---


def make_run_row(**overrides: Any) -> RunRow:
    fields: dict[str, Any] = {
        "id": RUN_ID,
        "agent_id": AGENT_ID,
        "status": "succeeded",
        "input": "where is order 42?",
        "output": "It was delivered.",
        "error": None,
        "iterations": 2,
        "input_tokens": 10,
        "output_tokens": 5,
    }
    fields.update(overrides)
    row = RunRow(**fields)
    row.created_at = datetime(2026, 8, 12, tzinfo=UTC)
    return row


def make_step_row(ordinal: int, **overrides: Any) -> RunStepRow:
    fields: dict[str, Any] = {
        # Derived from the ordinal so that a row and the ``RunStepOut`` a test expects from it
        # agree without either being told the other's key. The database assigns a real one; a
        # detached instance has none until it is flushed.
        "id": uuid.UUID(int=ordinal),
        "run_id": RUN_ID,
        "ordinal": ordinal,
        "iteration": 1,
        "type": "text",
        "payload": {"text": f"step {ordinal}"},
        "duration_ms": 12,
    }
    fields.update(overrides)
    return RunStepRow(**fields)


def make_step(ordinal: int) -> RunStepOut:
    return RunStepOut(
        id=str(uuid.UUID(int=ordinal)),
        ordinal=ordinal,
        iteration=1,
        type="text",
        payload={"text": f"step {ordinal}"},
        duration_ms=12,
    )


def make_event(ordinal: int | None, iteration: int = 1) -> AgentEvent:
    return AgentEvent(
        type=StepType.TEXT,
        iteration=iteration,
        payload={"text": f"live {ordinal}"},
        ordinal=ordinal,
    )


def state(status: str, iterations: int = 1) -> RunStatusOut:
    return RunStatusOut(status=status, iterations=iterations)


def ordinals_of(frames: list[dict[str, str]]) -> list[int]:
    return [json.loads(frame["data"])["ordinal"] for frame in frames if frame["event"] == "step"]


def events_of(frames: list[dict[str, str]]) -> list[str]:
    return [frame["event"] for frame in frames]


# --- Doubles for the stream ---


class FakeStream:
    """The live events of one run, scripted, with the waits recorded.

    ``None`` is a legitimate answer and the one the stream's only exit depends on — it is
    what a bounded wait that expired looks like, and therefore what a run that finished
    without publishing anything looks like. Once the script runs out this answers ``None``
    for ever, which is exactly the condition under which a stream that only ends on an
    event never ends at all.
    """

    def __init__(self, script: list[AgentEvent | None], journal: list[str]) -> None:
        self._script = list(script)
        self._journal = journal
        self.waits = 0

    async def next_event(self, timeout: float | None = None) -> AgentEvent | None:
        self.waits += 1
        self._journal.append("wait")
        # A real wait suspends, and this one has to as well: without it a stream that never
        # ends is a loop the event loop never regains control of, and the deadline below
        # could not fire on the very defect it is watching for.
        await asyncio.sleep(0)
        return self._script.pop(0) if self._script else None


class FakeBus:
    """A bus whose subscription records when it went live, and when it was left."""

    def __init__(self, script: list[AgentEvent | None] | None = None) -> None:
        self.journal: list[str] = []
        self.stream = FakeStream(script or [], self.journal)
        self.entered = False
        self.exit_began = False
        self.exit_finished = False

    @asynccontextmanager
    async def subscription(self, run_id: str) -> AsyncIterator[FakeStream]:
        self.entered = True
        self.journal.append("subscribe")
        try:
            yield self.stream
        finally:
            self.exit_began = True
            self.journal.append("unsubscribe")
            # The real one closes a connection here, which is an ``await``. Whether that
            # await ever completes is the subject of the disconnect tests below.
            await asyncio.sleep(0)
            self.exit_finished = True

    async def publish(self, run_id: str, event: AgentEvent) -> None:  # pragma: no cover
        raise AssertionError("the stream never publishes")

    async def close(self) -> None:
        self.journal.append("bus-closed")


class Database:
    """Stands in for the two module-level readers, recording every look in one journal.

    States are scripted and consumed one per look, the last one repeating, so a test can
    say "running, then succeeded" without knowing how many times the stream will ask. The
    steps are a live list: appending to it between looks is how a step written while the
    stream was busy elsewhere is expressed.
    """

    def __init__(
        self,
        journal: list[str],
        *,
        states: list[RunStatusOut | None],
        steps: list[RunStepOut] | None = None,
        arriving: list[RunStepOut] | None = None,
    ) -> None:
        self._journal = journal
        self._states = list(states)
        self.steps: list[RunStepOut] = list(steps or [])
        self.arriving: list[RunStepOut] = list(arriving or [])
        self.state_reads = 0

    async def read_state(self, run_id: uuid.UUID) -> RunStatusOut | None:
        self.state_reads += 1
        self._journal.append("state")
        return self._states.pop(0) if len(self._states) > 1 else self._states[0]

    async def read_steps_after(self, run_id: uuid.UUID, ordinal: int) -> list[RunStepOut]:
        self._journal.append(f"steps>{ordinal}")
        found = [step for step in self.steps if step.ordinal > ordinal]
        # ``arriving`` lands *after* this read and in time for the next one: it is a step
        # written while the stream was busy elsewhere, which is the window nothing the
        # subscription does can close and the flush at the end exists for.
        self.steps.extend(self.arriving)
        self.arriving = []
        return found


def wire(
    monkeypatch: pytest.MonkeyPatch,
    *,
    states: list[RunStatusOut | None],
    steps: list[RunStepOut] | None = None,
    arriving: list[RunStepOut] | None = None,
    script: list[AgentEvent | None] | None = None,
) -> tuple[FakeBus, Database]:
    """A bus and a database sharing one journal, with the module's readers replaced."""
    bus = FakeBus(script)
    database = Database(bus.journal, states=states, steps=steps, arriving=arriving)
    monkeypatch.setattr(routes, "read_state", database.read_state)
    monkeypatch.setattr(routes, "read_steps_after", database.read_steps_after)
    return bus, database


async def collect(frames: AsyncIterator[dict[str, str]]) -> list[dict[str, str]]:
    """Every frame the stream produces, on a deadline.

    A stream that never ends is the failure two of the recorded defects produce, and it has
    to arrive as a test failure that names it rather than as a suite that hangs.
    """

    async def drain() -> list[dict[str, str]]:
        return [frame async for frame in frames]

    try:
        return await asyncio.wait_for(drain(), timeout=STREAM_DEADLINE)
    except TimeoutError:
        raise AssertionError("the stream never ended: no terminal frame was produced") from None


# --- The stream: order, deduplication, and how it ends ---


async def test_the_subscription_is_live_before_the_history_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ordering the whole design rests on, and the one nothing else can catch.

    Pub/sub has no replay. History first and subscription second loses every step published
    in between — and if the run *finishes* in between, nothing further is ever published,
    so the stream's only exit never arrives and the client waits for ever on a connection
    nobody closes. Asserted on the journal rather than on the frames because the frames
    look identical either way, right up to the run that ends inside the window.
    """
    bus, _ = wire(monkeypatch, states=[state("succeeded")], steps=[make_step(1)])

    await collect(routes.run_event_stream(RUN_ID, bus))

    assert bus.journal[:2] == ["subscribe", "steps>0"]


async def test_the_stored_history_arrives_before_the_live_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A client that connects late is owed everything that already happened, in order."""
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        steps=[make_step(1), make_step(2)],
        script=[make_event(3)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert ordinals_of(frames) == [1, 2, 3]


async def test_a_step_delivered_from_both_sources_is_sent_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cost of subscribing first, and what the ordinal is for.

    A step written before the history read and published after the subscription went live
    reaches the stream twice. Nothing but the ordinal identifies the two as one step — the
    payloads are equal, and a reader counting its own deliveries would number the copy as a
    new step and hand the client a history with a repeat in it.
    """
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        steps=[make_step(1), make_step(2)],
        script=[make_event(2), make_event(3)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert ordinals_of(frames) == [1, 2, 3]


async def test_a_run_that_finished_without_publishing_anything_still_ends_the_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The defect that hangs a client for ever, and the reason the wait is bounded.

    The executor publishes what the runtime emitted and then writes the terminal state
    through the store — no frame is published for the ending. So a stream whose terminal
    check runs only after an event waits on an event that will never exist. Here the bus
    delivers nothing at all, which is also what a Redis outage for the length of a run
    looks like, and the run still has to be reported as finished.
    """
    bus, database = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        steps=[make_step(1)],
        script=[],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert events_of(frames) == ["step", "status", "done"]
    # It went and looked rather than being told: the wait expired first.
    assert bus.stream.waits >= 1
    assert database.state_reads >= 2


async def test_a_run_that_is_already_finished_is_reported_without_waiting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ordinary case — an operator opening a run from yesterday — costs no wait at all."""
    bus, _ = wire(monkeypatch, states=[state("succeeded", 3)], steps=[make_step(1), make_step(2)])

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert events_of(frames) == ["step", "step", "done"]
    assert bus.stream.waits == 0


async def test_the_done_frame_reports_the_terminal_state_as_json_the_library_wrote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Serialised, not interpolated.

    The draft built this frame as ``f'{{"status": "{run.status}"}}'`` two lines below a
    ``model_dump_json()``. Nothing can inject through a status column today — the values
    come from an enum — but hand-rolled JSON in a module that already has a serialiser is a
    line that stops being safe the moment the value's source changes, and it silently
    dropped the iteration count the spec's frame carries.
    """
    bus, _ = wire(monkeypatch, states=[state("failed", 4)])

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert json.loads(frames[-1]["data"]) == {"status": "failed", "iterations": 4}


async def test_a_step_the_bus_skipped_still_reaches_the_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hole in the middle, and why the mark is contiguous rather than highest-seen.

    ``RunExecutor._publish`` swallows a failed publish by decision — a Redis hiccup must
    not fail a run whose work is durable — so one failed publish followed by successful
    ones is exactly this: 3 never arrives, 4 does. A mark that took the highest ordinal
    seen would stand at 4 and the flush would ask for what came after 4, so this client's
    timeline would keep a two-step hole for as long as the page stayed open. Nothing about
    the tail catches it: 4 is delivered, ``done`` is delivered, and only 3 is missing.
    """
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        arriving=[make_step(1), make_step(2), make_step(3), make_step(4)],
        script=[make_event(1), make_event(2), make_event(4)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    # 3 arrives late and 4 arrives twice, which is the price: the client deduplicates on
    # the ordinal and orders by it. What it must not be is absent.
    assert ordinals_of(frames) == [1, 2, 4, 3, 4]
    assert events_of(frames)[-1] == "done"


async def test_a_step_published_past_a_gap_is_not_held_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other reading of the fix, and the wrong one.

    Refusing to yield anything that is not the next ordinal would also keep the mark
    honest, and it would stall the live view on a step that is never coming: a run
    publishing 4 through 40 after one lost frame would show nothing further until it
    ended. The step goes out at once and the mark stays where it is — those are separate
    decisions, and this test is the second one.
    """
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        arriving=[make_step(1), make_step(2)],
        script=[make_event(2)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    # 2 before 1: the live event overtook the step the bus dropped, and the flush brought
    # 1 along afterwards rather than the live view waiting for it.
    assert ordinals_of(frames) == [2, 1, 2]


async def test_the_flush_after_a_gap_asks_only_from_the_hole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Standing still is not the same as starting over.

    A mark that fell back to the resumption point, or that was never moved by a live event
    at all, would also close the hole — by re-sending the whole run to every client at the
    end of it. The mark advances through the contiguous events and stops at the gap, so
    what is re-read is the tail past the gap and nothing before it.
    """
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        arriving=[make_step(n) for n in range(1, 6)],
        script=[make_event(1), make_event(2), make_event(3), make_event(5)],
    )

    await collect(routes.run_event_stream(RUN_ID, bus))

    assert [look for look in bus.journal if look.startswith("steps>")] == ["steps>0", "steps>3"]


async def test_a_step_the_live_stream_never_delivered_arrives_before_done(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The window the subscription cannot close, shut by the record instead.

    A step written between the history read and the status read is published to a live
    subscription — which is not read again before the terminal check, because the run has
    already ended. Re-reading the tail of the history on the way out is what makes the
    guarantee "a client that saw ``done`` saw every step" hold whatever the bus did, and it
    costs one query per stream.
    """
    bus, _ = wire(
        monkeypatch,
        states=[state("succeeded")],
        steps=[make_step(1)],
        arriving=[make_step(2)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert ordinals_of(frames) == [1, 2]
    assert events_of(frames)[-1] == "done"


async def test_the_ordinal_travels_as_the_frames_sse_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``id:`` is the client's deduplication key and its resumption token in one.

    ``EventSource`` exposes it as ``lastEventId`` and sends it back as ``Last-Event-ID`` on
    reconnect, so the number that lets this stream drop a duplicate is the number that lets
    the next one skip the history. The status frames carry none: they are not steps, and an
    id on one would move a reconnecting client's resumption point onto a position that has
    no place in the history.
    """
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        steps=[make_step(4)],
        script=[make_event(5)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert events_of(frames) == ["step", "status", "step", "done"]
    assert [frame.get("id") for frame in frames] == ["4", None, "5", None]


async def test_resuming_asks_only_for_what_the_client_has_not_seen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A reconnecting browser should not be handed the whole run a second time."""
    bus, _ = wire(
        monkeypatch,
        states=[state("succeeded")],
        steps=[make_step(1), make_step(2), make_step(3)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus, after=2))

    assert ordinals_of(frames) == [3]
    assert "steps>2" in bus.journal


async def test_a_live_event_the_client_already_has_is_dropped_on_resume(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The resumption point deduplicates the live stream too, not only the history."""
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        steps=[make_step(1), make_step(2)],
        script=[make_event(2), make_event(3)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus, after=2))

    assert ordinals_of(frames) == [3]


async def test_an_event_with_no_ordinal_is_not_delivered_live_and_is_not_lost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A worker publishing an event from before the ordinal travelled with it.

    Delivered as it stands it would carry no ``id``, so the client could not deduplicate it
    against the history — and the history is where it already is, because the step is
    written before it is published. Dropping it here and letting the flush hand it over
    with the ordinal it was stored at is the reading that cannot produce a repeat.
    """
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        steps=[make_step(1)],
        arriving=[make_step(2)],
        script=[make_event(None)],
    )

    with capture_logs() as logs:
        frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert ordinals_of(frames) == [1, 2]
    assert "run.event_without_ordinal" in [entry["event"] for entry in logs]


async def test_a_run_that_starts_while_it_is_watched_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A viewer of a queued run has to be told when a worker picked it up.

    Without this the only two frames a pending run ever produces are ``status: pending``
    and, much later, ``done`` — and everything in between looks the same as a broker that
    never delivered the task.
    """
    bus, _ = wire(
        monkeypatch,
        states=[state("pending", 0), state("running", 1), state("succeeded", 2)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert events_of(frames) == ["status", "status", "done"]
    assert [json.loads(frame["data"])["status"] for frame in frames] == [
        "pending",
        "running",
        "succeeded",
    ]


async def test_the_status_is_not_repeated_while_it_does_not_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tick is a poll, and a poll that emitted a frame each time would be a busy loop
    on the client as well as on the database."""
    bus, _ = wire(
        monkeypatch,
        states=[state("running"), state("running"), state("running"), state("succeeded")],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert events_of(frames) == ["status", "done"]


async def test_the_database_is_not_asked_about_the_run_on_every_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A chatty run must not become one query per step per viewer.

    The draft re-read the run after every event, which is a round trip per step of every
    open stream — and buys nothing, because the state that ends the stream is written
    *after* the last event, so the read that finds it is always a later one.
    """
    bus, database = wire(
        monkeypatch,
        states=[state("running"), state("succeeded")],
        script=[make_event(1), make_event(2), make_event(3)],
    )

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert ordinals_of(frames) == [1, 2, 3]
    # One before the loop and one on the tick that ended it — not one per event.
    assert database.state_reads == 2


async def test_a_run_deleted_underneath_its_own_stream_closes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """There is no terminal state left to report, and nothing more will be published.

    Reported as a closed stream and a log line rather than a ``done`` frame invented for
    the occasion: the client asked what happened to a run, and the truthful answer is that
    the run is gone.
    """
    bus, _ = wire(monkeypatch, states=[state("running"), None], steps=[make_step(1)])

    with capture_logs() as logs:
        frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert events_of(frames) == ["step", "status"]
    assert "run.stream_lost_its_run" in [entry["event"] for entry in logs]


async def test_the_subscription_is_left_when_the_stream_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ordinary exit: the block closes, and the connection under it goes back."""
    bus, _ = wire(monkeypatch, states=[state("succeeded")])

    await collect(routes.run_event_stream(RUN_ID, bus))

    assert bus.exit_finished is True
    assert bus.journal[-1] == "unsubscribe"


# --- Reading the database: one short session per look ---


class SpySession:
    """A session that answers the two reads and records that it was closed."""

    def __init__(self, factory: SpyFactory) -> None:
        self._factory = factory
        self.closed = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.closed = True
        self._factory.open_sessions -= 1

    async def get(self, entity: Any, identity: Any, **_: Any) -> RunRow | None:
        return self._factory.run

    async def execute(self, statement: Select[Any]) -> Any:
        class Result:
            def __init__(self, rows: list[RunStepRow]) -> None:
                self._rows = rows

            def scalars(self) -> list[RunStepRow]:
                return self._rows

        return Result(self._factory.steps)


class SpyFactory:
    """The session factory, counting how many sessions are open at any moment."""

    def __init__(self, run: RunRow | None, steps: list[RunStepRow] | None = None) -> None:
        self.run = run
        self.steps = steps or []
        self.sessions: list[SpySession] = []
        self.open_sessions = 0

    def session(self) -> SpySession:
        session = SpySession(self)
        self.sessions.append(session)
        self.open_sessions += 1
        return session


def spy_factory(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> SpyFactory:
    factory = SpyFactory(**kwargs)
    monkeypatch.setattr(routes, "get_session_factory", lambda: factory.session)
    return factory


async def test_each_look_at_the_database_opens_and_closes_a_session_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole reason this handler asks FastAPI for no session.

    A dependency with ``yield`` is closed after the response, and this response is finished
    when the run is — so a viewer of a ten-minute run would hold a pool connection and an
    idle transaction for ten minutes, with VACUUM blocked behind it. A fresh session per
    look also takes a fresh snapshot, which is what makes the status appear to change at
    all: under REPEATABLE READ one session would report the status it first read for ever,
    and the loop would never end.
    """
    factory = spy_factory(monkeypatch, run=make_run_row(), steps=[make_step_row(1)])

    await routes.read_state(RUN_ID)
    await routes.read_state(RUN_ID)
    await routes.read_steps_after(RUN_ID, 0)

    assert len(factory.sessions) == 3
    assert [session.closed for session in factory.sessions] == [True, True, True]


async def test_the_stream_holds_no_session_while_it_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Driven through the real readers, because the claim is about the sessions they open."""
    factory = spy_factory(monkeypatch, run=make_run_row(status="running"))
    bus = FakeBus([])
    open_while_waiting: list[int] = []

    original = bus.stream.next_event

    async def waiting(timeout: float | None = None) -> AgentEvent | None:
        open_while_waiting.append(factory.open_sessions)
        factory.run = make_run_row(status="succeeded")
        return await original(timeout)

    bus.stream.next_event = waiting  # type: ignore[method-assign]

    frames = await collect(routes.run_event_stream(RUN_ID, bus))

    assert events_of(frames)[-1] == "done"
    assert open_while_waiting == [0]


async def test_reading_the_state_of_a_run_that_is_not_there_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy_factory(monkeypatch, run=None)

    assert await routes.read_state(RUN_ID) is None


async def test_the_steps_are_read_out_before_the_session_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ``RunStepRow`` handed out of the block is detached from the session that could
    have loaded the rest of it, and the failure surfaces wherever it is finally read."""
    spy_factory(monkeypatch, run=make_run_row(), steps=[make_step_row(2)])

    steps = await routes.read_steps_after(RUN_ID, 1)

    assert steps == [make_step(2)]
    assert all(isinstance(step, RunStepOut) for step in steps)


# --- The resumption header ---


@pytest.mark.parametrize(
    ("header", "expected"),
    [(None, 0), ("", 0), ("7", 7), ("0", 0), ("-3", 0), ("nonsense", 0), ("3.5", 0)],
)
def test_the_resumption_point_falls_back_to_the_whole_history(
    header: str | None, expected: int
) -> None:
    """Anything at all can arrive in that header — a client is not necessarily a browser.

    Replaying a history the client already has is a duplicate it drops on the ordinal;
    trusting a number that came from nowhere would withhold steps and say nothing.
    """
    assert routes._resume_from(header) == expected


# --- The handlers ---


class FakeResult:
    def __init__(self, rows: list[Any] | None = None, rowcount: int = 0) -> None:
        self._rows = rows or []
        self.rowcount = rowcount

    def scalars(self) -> list[Any]:
        return self._rows


class FakeSession:
    """The calls ``RunRepository`` makes for the two read handlers."""

    def __init__(
        self,
        *,
        rows: list[RunRow] | None = None,
        found: RunRow | None = None,
        steps: list[RunStepRow] | None = None,
        cancels: bool = True,
    ) -> None:
        self._rows = rows or []
        self._found = found
        self._steps = steps or []
        self._cancels = cancels
        self.selects: list[Any] = []
        self.updates: list[Any] = []
        self.calls: list[str] = []

    async def get(self, entity: Any, identity: Any, **_: Any) -> RunRow | None:
        return self._found

    async def execute(self, statement: Any) -> FakeResult:
        if isinstance(statement, Update):
            # The conditional cancellation. `rowcount` is the whole answer: 1 means this
            # caller moved the run, 0 means it had already finished.
            self.updates.append(statement)
            return FakeResult(rowcount=1 if self._cancels else 0)
        assert isinstance(statement, Select)
        self.selects.append(statement)
        if statement.column_descriptions[0]["entity"] is RunStepRow:
            return FakeResult(list(self._steps))
        return FakeResult(list(self._rows))

    async def commit(self) -> None:
        self.calls.append("commit")

    async def refresh(self, row: Any) -> None:
        return None


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The application module with the environment ``create_app`` needs. See ``test_api_app``."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


def client(api: ModuleType, session: FakeSession, bus: Any = None) -> AsyncClient:
    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    if bus is not None:
        app.dependency_overrides[get_bus] = lambda: bus
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_listing_returns_the_stored_runs(api: ModuleType) -> None:
    async with client(api, FakeSession(rows=[make_run_row()])) as http:
        response = await http.get("/api/v1/runs")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [str(RUN_ID)]


async def test_the_list_carries_no_steps(api: ModuleType) -> None:
    """The index of a table that grows by a row per execution, times an unbounded history."""
    session = FakeSession(rows=[make_run_row()], steps=[make_step_row(1)])

    async with client(api, session) as http:
        response = await http.get("/api/v1/runs")

    assert response.json()["items"][0]["steps"] == []
    assert len(session.selects) == 1


async def test_a_last_page_carries_no_cursor(api: ModuleType) -> None:
    """The absence of a cursor is what lets a caller stop.

    Emitted from "a full page means there is more" instead, the last page of an exactly-full
    list would hand out a cursor to an empty one — and a caller walking the list would make
    one pointless request per pass for ever.
    """
    async with client(api, FakeSession(rows=[make_run_row()])) as http:
        response = await http.get("/api/v1/runs")

    assert response.json()["next_cursor"] is None


async def test_a_full_page_carries_a_cursor_and_does_not_leak_the_extra_row(
    api: ModuleType,
) -> None:
    """The page asks for one row more than it returns; the extra one only answers a question.

    Returned instead, it would make every page one row longer than the ``limit`` the caller
    asked for — and the caller's own cursor would then skip that row on the next request.
    """
    rows = [make_run_row(id=uuid.uuid4()) for _ in range(3)]

    async with client(api, FakeSession(rows=rows)) as http:
        response = await http.get("/api/v1/runs?limit=2")

    body = response.json()
    assert len(body["items"]) == 2
    assert body["next_cursor"] is not None


async def test_a_cursor_reaches_the_statement_rather_than_filtering_what_came_back(
    api: ModuleType,
) -> None:
    session = FakeSession(rows=[make_run_row()])
    cursor = encode_cursor(datetime(2026, 8, 13, tzinfo=UTC), RUN_ID)

    async with client(api, session) as http:
        response = await http.get(f"/api/v1/runs?cursor={cursor}")

    assert response.status_code == 200
    assert session.selects[0].whereclause is not None


async def test_a_cursor_this_api_did_not_issue_is_a_400(api: ModuleType) -> None:
    """Refused rather than treated as the beginning.

    Starting from the top would hand a client walking ``next_cursor`` the first page again,
    for ever — a loop that looks like working software and reads the same rows until someone
    notices the list never ends.
    """
    async with client(api, FakeSession(rows=[])) as http:
        response = await http.get("/api/v1/runs?cursor=not-one-of-ours")

    assert response.status_code == 400


@pytest.mark.parametrize("limit", [0, -1, 201])
async def test_a_limit_outside_the_permitted_range_is_refused(api: ModuleType, limit: int) -> None:
    """The ceiling is a limit, not a courtesy: this endpoint has no authentication."""
    async with client(api, FakeSession(rows=[])) as http:
        response = await http.get(f"/api/v1/runs?limit={limit}")

    assert response.status_code == 422


async def test_the_list_can_be_narrowed_to_one_agent(api: ModuleType) -> None:
    """The filter reaches the statement rather than being applied to what came back."""
    filtered = FakeSession(rows=[make_run_row()])
    unfiltered = FakeSession(rows=[make_run_row()])

    async with client(api, filtered) as http:
        response = await http.get(f"/api/v1/runs?agent_id={AGENT_ID}")
    async with client(api, unfiltered) as http:
        await http.get("/api/v1/runs")

    assert response.status_code == 200
    assert str(AGENT_ID) in str(filtered.selects[0].compile().params)
    assert str(AGENT_ID) not in str(unfiltered.selects[0].compile().params)


async def test_a_malformed_agent_filter_is_a_422(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.get("/api/v1/runs?agent_id=nonsense")

    assert response.status_code == 422
    assert session.selects == []


async def test_reading_one_run_returns_its_whole_history(api: ModuleType) -> None:
    session = FakeSession(found=make_run_row(), steps=[make_step_row(1), make_step_row(2)])

    async with client(api, session) as http:
        response = await http.get(f"/api/v1/runs/{RUN_ID}")

    body = response.json()
    assert response.status_code == 200
    assert body["output"] == "It was delivered."
    assert [step["ordinal"] for step in body["steps"]] == [1, 2]


async def test_reading_a_run_that_is_not_there_is_a_404(api: ModuleType) -> None:
    async with client(api, FakeSession(found=None)) as http:
        response = await http.get(f"/api/v1/runs/{RUN_ID}")

    assert response.status_code == 404
    assert response.json()["detail"] == "run not found"
    assert response.json()["code"] == "run_not_found"


async def test_streaming_a_run_that_is_not_there_is_a_404(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last moment a missing run can still be an HTTP status.

    Once the stream is open the status line has gone out, and the only way left to say the
    run does not exist is a frame no client has agreed to read.
    """

    async def absent(run_id: uuid.UUID) -> RunStatusOut | None:
        return None

    monkeypatch.setattr(routes, "read_state", absent)

    async with client(api, FakeSession(), bus=FakeBus()) as http:
        response = await http.get(f"/api/v1/runs/{RUN_ID}/events")

    assert response.status_code == 404
    assert response.json()["detail"] == "run not found"
    assert response.json()["code"] == "run_not_found"


async def test_the_stream_starts_from_the_last_event_the_client_saw(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The header a browser sends by itself after a dropped connection."""
    resumed: list[int] = []

    async def present(run_id: uuid.UUID) -> RunStatusOut | None:
        return state("succeeded")

    def stream(run_id: uuid.UUID, bus: Any, *, after: int = 0) -> AsyncIterator[dict[str, str]]:
        resumed.append(after)

        async def nothing() -> AsyncIterator[dict[str, str]]:
            return
            yield  # pragma: no cover  makes this an async generator function

        return nothing()

    monkeypatch.setattr(routes, "read_state", present)
    monkeypatch.setattr(routes, "run_event_stream", stream)

    async with client(api, FakeSession(), bus=FakeBus()) as http:
        await http.get(f"/api/v1/runs/{RUN_ID}/events", headers={"Last-Event-ID": "12"})
        await http.get(f"/api/v1/runs/{RUN_ID}/events")

    assert resumed == [12, 0]


async def test_the_stream_is_served_as_an_event_stream(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The frames as a client receives them: named events, an id, and JSON bodies."""

    async def present(run_id: uuid.UUID) -> RunStatusOut | None:
        return state("succeeded", 2)

    async def history(run_id: uuid.UUID, ordinal: int) -> list[RunStepOut]:
        return [make_step(1)]

    monkeypatch.setattr(routes, "read_state", present)
    monkeypatch.setattr(routes, "read_steps_after", history)

    async with client(api, FakeSession(), bus=FakeBus()) as http:
        response = await http.get(f"/api/v1/runs/{RUN_ID}/events")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    body = response.text
    assert "id: 1" in body
    assert "event: step" in body
    assert 'event: done\r\ndata: {"status":"succeeded","iterations":2}' in body


# --- The client that goes away ---


def asgi_scope(path: str) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"test")],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
    }


async def drive_until_disconnect(app: Any, path: str, *, frames: int = 3) -> list[dict[str, Any]]:
    """Speak ASGI directly and hang up mid-stream.

    No HTTP client can be made to do this: a disconnect has to arrive as an ASGI message
    while the response is still producing, and that is the only way to exercise what the
    generator does when nobody is listening any more.
    """
    sent: list[dict[str, Any]] = []
    hung_up = asyncio.Event()

    async def receive() -> dict[str, Any]:
        if not sent:
            return {"type": "http.request"}
        await hung_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)
        if len(sent) >= frames:
            hung_up.set()

    await asyncio.wait_for(app(asgi_scope(path), receive, send), timeout=STREAM_DEADLINE)
    return sent


async def test_a_client_that_hangs_up_unwinds_the_subscription_block(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Confirmed rather than assumed, and the answer is "partly".

    sse_starlette cancels the generator through an anyio cancel scope. The ``async with``
    body is left — the ``finally`` runs — but a cancel scope re-delivers cancellation at
    every checkpoint inside it, so the first ``await`` in the exit path raises before it can
    complete. Anything the exit needs to *finish* therefore does not, which is why the real
    subscription's ``pubsub.aclose()`` cannot be the thing that reclaims the connection, and
    why nothing load-bearing may be put in that block's cleanup.
    """
    forever: list[AgentEvent | None] = [make_event(n) for n in range(1, 50)]
    bus, _ = wire(monkeypatch, states=[state("running")], script=forever)

    app = api.create_app()
    app.dependency_overrides[get_bus] = lambda: bus

    await drive_until_disconnect(app, f"/api/v1/runs/{RUN_ID}/events")

    assert bus.entered is True
    assert bus.exit_began is True
    assert bus.exit_finished is False


async def test_the_bus_is_closed_even_when_the_client_hangs_up(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What actually reclaims the connection, and the reason the leak is bounded.

    The generator's own cleanup cannot finish (above), so the subscription's connection is
    still checked out when the response ends. FastAPI runs a dependency's exit code after
    the response — outside the cancel scope that killed the generator — so ``deps.get_bus``
    closes the client, and closing a redis-py client disconnects the connections in use as
    well as the idle ones. Without that this route would leak one connection per viewer who
    closed a tab.
    """
    forever: list[AgentEvent | None] = [make_event(n) for n in range(1, 50)]
    bus, _ = wire(monkeypatch, states=[state("running")], script=forever)
    closed: list[str] = []

    async def bus_dependency() -> AsyncIterator[FakeBus]:
        try:
            yield bus
        finally:
            await bus.close()
            closed.append("closed")

    app = api.create_app()
    app.dependency_overrides[get_bus] = bus_dependency

    await drive_until_disconnect(app, f"/api/v1/runs/{RUN_ID}/events")

    assert closed == ["closed"]


class TestCancellingARun:
    """`POST /runs/{id}/cancel` — the first writer `RunStatus.CANCELLED` has ever had.

    Phase 1 named the status and left it unwritten, and said why in `tasks.runs`: a revoked
    task is killed, so the process that would have recorded the cancellation is the one being
    killed. Writing it from the route is what closes that.

    Two halves with different guarantees, and the tests keep them apart. A *pending* run that
    is cancelled never runs — the transition is atomic and `claim` accepts only `pending`. A
    *running* one is signalled, which is best effort and stays best effort.
    """

    async def test_a_pending_run_is_taken_out_of_reach_of_every_worker(
        self, api: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        revoked: list[str] = []
        monkeypatch.setattr(routes, "revoke_task", revoked.append)
        run = make_run_row(status="pending")
        session = FakeSession(found=run)

        async with client(api, session) as http:
            response = await http.post(f"/api/v1/runs/{RUN_ID}/cancel")

        assert response.status_code == 200
        # The row moves before the worker is told, which is what makes the pending half
        # exact: `claim` accepts only `pending`, so a run that is no longer pending cannot
        # be started by the delivery that is still in the queue.
        # Revoked by the run's own id: the task was published under it, so there is no
        # handle to look up and no window where a run exists without one.
        assert revoked == [str(RUN_ID)]
        # Asserted on the statement, not on the outcome. The double answers `rowcount` from
        # its own flag and cannot evaluate a `WHERE`, so a version of this that checked only
        # the response would pass with the condition deleted — which would let a cancellation
        # overwrite a run that had already succeeded. Whether Postgres honours the clause is
        # the integration suite's claim; that the clause is *sent* is this one's.
        assert "status IN" in " ".join(str(session.updates[0]).split())

    async def test_a_run_that_already_finished_is_left_exactly_as_it_finished(
        self, api: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Overwriting a `succeeded` row with `cancelled` would erase the answer the operator
        was about to read."""
        revoked: list[str] = []
        monkeypatch.setattr(routes, "revoke_task", revoked.append)
        session = FakeSession(found=make_run_row(status="succeeded"), cancels=False)

        async with client(api, session) as http:
            response = await http.post(f"/api/v1/runs/{RUN_ID}/cancel")

        assert response.status_code == 409
        assert response.json()["code"] == "run_already_finished"
        assert revoked == []

    async def test_a_broker_that_cannot_be_reached_does_not_fail_the_request(
        self, api: ModuleType, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The row already says cancelled and no worker can claim it. A process that may
        still be working is settled by its own terminal write or by the tick's sweep, and
        neither is worth failing this request over."""

        def explode(task_id: str) -> None:
            raise OSError("connection refused")

        monkeypatch.setattr(routes, "revoke_task", explode)
        async with client(api, FakeSession(found=make_run_row(status="running"))) as http:
            response = await http.post(f"/api/v1/runs/{RUN_ID}/cancel")

        assert response.status_code == 200

    async def test_cancelling_a_run_that_is_not_there_is_a_404(self, api: ModuleType) -> None:
        async with client(api, FakeSession(found=None)) as http:
            response = await http.post(f"/api/v1/runs/{RUN_ID}/cancel")

        assert response.status_code == 404
        assert response.json()["code"] == "run_not_found"


# --- The tree the timeline builds from ------------------------------------------------


def test_a_stored_step_publishes_its_own_key_and_the_one_it_hangs_from() -> None:
    """A flat list is the one shape a delegation's block cannot be recovered from: the
    ordinals interleave, so "everything between the delegation and its result" is a guess
    that is wrong as soon as a coordinator delegates twice at once."""
    parent = uuid.UUID(int=1)
    child = make_step_row(2, parent_step_id=parent)

    published = routes._step_out(child)

    assert published.id == str(uuid.UUID(int=2))
    assert published.parent_step_id == str(parent)


def test_a_step_of_the_run_s_own_agent_hangs_from_nothing() -> None:
    assert routes._step_out(make_step_row(1)).parent_step_id is None


def test_a_live_frame_carries_the_same_two_keys_as_a_stored_one() -> None:
    """One shape, because the browser merges the two sources into one list. A live frame that
    described the relationship differently would need a second nesting rule, and two rules
    over one list is how the halves end up disagreeing about a step."""
    parent = uuid.UUID(int=1)
    event = make_event(2).model_copy(update={"id": uuid.UUID(int=2), "parent_step_id": parent})

    frame = routes._live_step(event)

    assert frame.id == str(uuid.UUID(int=2))
    assert frame.parent_step_id == str(parent)
