"""Run reads and the SSE stream against a real Postgres and a real Redis.

Everything decidable without a server is in ``tests/unit/test_api_run_routes.py`` — the
frame ordering, the deduplication, the exit on the timeout tick, the resumption point.
What is left here is what only the real thing can answer:

* that ``list_steps(run_id, after=...)`` really is a cursor over the stored history, and
  that the ordinals it filters on are the ones the INSERT computed;
* that a subscription opened before the history read really receives what is published
  after it — the ordering the whole stream design rests on, and the one thing a fake bus
  cannot prove;
* that the ordinal published with an event is the same number the row was stored at, end
  to end through ``DbRunStore``;
* and that a step written between the history read and the status read is delivered by the
  flush before ``done`` rather than lost, which is the guarantee that makes the stream
  correct even when Redis was never reachable.

No worker is running. Runs and steps are written directly, which is what lets a test place
a write in the exact window it means to exercise.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.adapters.redis_bus import RedisEventBus
from enxame.api.main import create_app
from enxame.api.routes.runs import run_event_stream
from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow
from enxame.db.repositories import RunRepository
from enxame.domain.events import AgentEvent, StepType
from enxame.domain.models import RunStatus
from enxame.services.db_run_store import DbRunStore

pytestmark = pytest.mark.integration


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


async def make_run(status: str = "running") -> RunRow:
    """An agent and one run of it, committed, with no worker that will ever claim it."""
    async with get_session_factory()() as session:
        agent = AgentRow(
            name=f"streamer_{uuid.uuid4().hex[:10]}",
            objective="Answer questions about orders.",
        )
        session.add(agent)
        await session.flush()
        run = RunRow(agent_id=agent.id, input="where is order 42?", status=status)
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return run


def step(text: str, iteration: int = 1) -> AgentEvent:
    return AgentEvent(type=StepType.TEXT, iteration=iteration, payload={"text": text})


async def store_step(run_id: uuid.UUID, event: AgentEvent) -> int:
    """Append a step the way the executor does, answering the ordinal it landed at."""
    async with get_session_factory()() as session:
        ordinal, _ = await DbRunStore(session).add_step(str(run_id), event)
        return ordinal


async def finish(run_id: uuid.UUID, status: str = "succeeded") -> None:
    async with get_session_factory()() as session:
        await RunRepository(session).finish(run_id, status, output="done")
        await session.commit()


async def collect(stream: Any, until: str = "done") -> list[dict[str, str]]:
    """Drain a frame generator up to and including the first frame of type ``until``."""
    frames: list[dict[str, str]] = []
    async for frame in stream:
        frames.append(frame)
        if frame["event"] == until:
            break
    return frames


# --- the stored history, and the cursor over it ---


async def test_the_ordinals_a_run_stores_are_consecutive_from_one() -> None:
    """The number the stream deduplicates on is assigned by the INSERT, not by a reader."""
    run = await make_run()

    ordinals = [await store_step(run.id, step(f"step {n}")) for n in range(1, 4)]

    assert ordinals == [1, 2, 3]


async def test_a_second_run_numbers_its_steps_from_one_again() -> None:
    """The correlated subquery is scoped to one run; two runs do not share a sequence."""
    first, second = await make_run(), await make_run()

    await store_step(first.id, step("only step of the first"))

    assert await store_step(second.id, step("only step of the second")) == 1


async def test_the_history_cursor_returns_only_what_comes_after() -> None:
    """``after`` is a cursor on the ordinal, which is what a resuming client sends back."""
    run = await make_run()
    for n in range(1, 4):
        await store_step(run.id, step(f"step {n}"))

    async with get_session_factory()() as session:
        rows = await RunRepository(session).list_steps(run.id, after=1)

    assert [row.ordinal for row in rows] == [2, 3]


async def test_a_finished_run_serves_its_whole_history_over_http() -> None:
    run = await make_run()
    await store_step(run.id, step("the only thing it said"))
    await finish(run.id)

    async with await client() as http:
        response = await http.get(f"/api/v1/runs/{run.id}")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "succeeded"
    assert [s["ordinal"] for s in body["steps"]] == [1]


async def test_a_run_that_is_not_there_is_a_404() -> None:
    async with await client() as http:
        assert (await http.get(f"/api/v1/runs/{uuid.uuid4()}")).status_code == 404
        assert (await http.get(f"/api/v1/runs/{uuid.uuid4()}/events")).status_code == 404


# --- the stream, against the real bus ---


async def test_a_run_that_already_ended_streams_its_history_and_stops() -> None:
    """The path that must never wait: there is nothing live left to wait for."""
    run = await make_run()
    await store_step(run.id, step("said before anyone watched"))
    await finish(run.id)
    bus = RedisEventBus()

    try:
        frames = await asyncio.wait_for(collect(run_event_stream(run.id, bus)), timeout=10)
    finally:
        await bus.close()

    assert [f["event"] for f in frames] == ["step", "done"]
    assert frames[0]["id"] == "1"


async def test_a_step_published_after_the_subscription_reaches_the_stream() -> None:
    """The ordering the design rests on, and the one a fake bus cannot establish.

    ``run_event_stream`` opens the subscription before it reads the history, so a step
    published from here — after the generator has yielded its first frame, and therefore
    after ``__aenter__`` returned — has to arrive live rather than be dropped.
    """
    run = await make_run()
    await store_step(run.id, step("already stored"))
    bus = RedisEventBus()
    frames: list[dict[str, str]] = []

    async def watch() -> None:
        async for frame in run_event_stream(run.id, bus):
            frames.append(frame)
            if frame["event"] == "done":
                return

    try:
        watcher = asyncio.create_task(watch())
        # One frame in hand means the subscription is live and the history has been read.
        while not frames:
            await asyncio.sleep(0.05)

        live = step("published while watched", iteration=2)
        ordinal = await store_step(run.id, live)
        await bus.publish(str(run.id), live.model_copy(update={"ordinal": ordinal}))
        await finish(run.id)
        await asyncio.wait_for(watcher, timeout=20)
    finally:
        await bus.close()

    steps = [f for f in frames if f["event"] == "step"]
    assert [f["id"] for f in steps] == ["1", "2"]
    assert frames[-1]["event"] == "done"


async def test_a_step_the_bus_never_carried_still_arrives_before_done() -> None:
    """The flush is what makes the stream correct without Redis having worked at all.

    Nothing is published here. The step is written straight to the database while the
    stream is waiting on its timeout tick, so the only route by which it can reach the
    client is the read that happens after the run leaves its live state.
    """
    run = await make_run()
    bus = RedisEventBus()
    frames: list[dict[str, str]] = []

    async def watch() -> None:
        async for frame in run_event_stream(run.id, bus):
            frames.append(frame)
            if frame["event"] == "done":
                return

    try:
        watcher = asyncio.create_task(watch())
        while not frames:
            await asyncio.sleep(0.05)

        await store_step(run.id, step("stored, never published"))
        await finish(run.id)
        await asyncio.wait_for(watcher, timeout=20)
    finally:
        await bus.close()

    steps = [f for f in frames if f["event"] == "step"]
    assert [f["id"] for f in steps] == ["1"]
    assert frames[-1]["event"] == "done"


async def test_a_reconnecting_client_is_not_sent_the_history_it_has() -> None:
    """``Last-Event-ID`` is the ordinal, so resumption costs no replay."""
    run = await make_run()
    for n in range(1, 4):
        await store_step(run.id, step(f"step {n}"))
    await finish(run.id)
    bus = RedisEventBus()

    try:
        frames = await asyncio.wait_for(collect(run_event_stream(run.id, bus, after=2)), timeout=10)
    finally:
        await bus.close()

    assert [f["id"] for f in frames if f["event"] == "step"] == ["3"]


# --- the terminal write, and what it must not overwrite ---


async def test_a_cancelled_run_is_not_finished_over_by_the_worker_it_killed() -> None:
    """The cancellation an operator was just told about has to survive the dying worker.

    Cancelling a run in flight writes ``cancelled`` from the API and then revokes the task
    with ``terminate``. The SIGTERM that reaches the worker raises something descended from
    ``BaseException``, so no ``except`` in ``RunExecutor`` matches and the ``finally`` writes
    the default terminal state it starts the run with — ``failed``, carrying the error that
    says the run reported no outcome. Written unconditionally, that lands *after* the
    cancellation and replaces it: the API answers ``cancelled`` and the row reads ``failed``
    a second later, with an error naming nothing the operator did.

    ``_cancel_update`` has refused to overwrite a finished run since Phase 4 — this is the
    same guarantee from the other side, and the half that was missing.
    """
    run = await make_run("running")

    async with get_session_factory()() as session:
        assert await RunRepository(session).cancel(run.id) is True
        await session.commit()

    # Exactly what the executor's ``finally`` does with the state it never got to change.
    async with get_session_factory()() as session:
        await DbRunStore(session).finish(
            str(run.id),
            RunStatus.FAILED,
            error="the run ended without reporting an outcome",
        )

    async with get_session_factory()() as session:
        stored = await RunRepository(session).get(run.id)
        assert stored is not None
        assert stored.status == "cancelled"
        assert stored.error is None


async def test_an_ordinary_run_still_records_how_it_ended() -> None:
    """The guard is on terminal statuses, not on finishing: the ordinary path is untouched."""
    run = await make_run("running")

    async with get_session_factory()() as session:
        await DbRunStore(session).finish(str(run.id), RunStatus.SUCCEEDED, output="the answer")

    async with get_session_factory()() as session:
        stored = await RunRepository(session).get(run.id)
        assert stored is not None
        assert stored.status == "succeeded"
        assert stored.output == "the answer"
