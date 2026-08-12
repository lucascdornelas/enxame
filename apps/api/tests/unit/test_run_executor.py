"""Tests for the executor that drives one run from a stored row to a terminal state.

The doubles here record what the executor asked for, never what a real store would have
computed for itself. Step ordinals are the case that matters: the database assigns them
inside the INSERT that appends the step, and the executor never sees one, so a double
that numbered its own steps would let a test assert ``[1, 2, 3]`` and prove only that the
double can count.

Most of what follows is about how a run *ends*. Every other component reads the terminal
state back — the API, the SSE stream, the operator's list of runs — and a run that ended
one way while recording another is a lie that outlives the process that told it.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.models import Agent, RunStatus
from enxame.graph.builder import IterationLimitExceeded
from enxame.services.run_executor import RunExecutor
from tests.fakes import FakeAgentRuntime, RaisingAgentRuntime

Journal = list[tuple[str, AgentEvent]]


class InMemoryRuns:
    """Stands in for the run store, keeping every write in memory."""

    def __init__(self, agent: Agent, journal: Journal | None = None) -> None:
        self.agent = agent
        self.journal: Journal = [] if journal is None else journal
        self.status = RunStatus.PENDING
        self.output: str | None = None
        self.error: str | None = None
        # A flag of its own, because ``finish`` overwrites ``status`` on every path: by
        # the time the executor returns, a run refused before it ever started looks
        # exactly like one that started and then failed.
        self.marked_running = False
        self.steps: list[AgentEvent] = []
        self.usage = Usage()

    async def load(self, run_id: str) -> tuple[Agent, str]:
        return self.agent, "where is order 42?"

    async def mark_running(self, run_id: str) -> None:
        self.marked_running = True
        self.status = RunStatus.RUNNING

    async def add_step(self, run_id: str, event: AgentEvent) -> None:
        self.steps.append(event)
        self.journal.append(("step", event))

    async def accumulate_usage(self, run_id: str, event: AgentEvent) -> None:
        self.usage.input_tokens += event.usage.input_tokens
        self.usage.output_tokens += event.usage.output_tokens

    async def finish(
        self, run_id: str, status: RunStatus, output: str | None = None, error: str | None = None
    ) -> None:
        self.status = status
        self.output = output
        self.error = error


class RecordingBus:
    def __init__(self, journal: Journal | None = None) -> None:
        self.published: list[AgentEvent] = []
        self.journal: Journal = [] if journal is None else journal

    async def publish(self, run_id: str, event: AgentEvent) -> None:
        self.published.append(event)
        self.journal.append(("publish", event))


class BrokenBus:
    """A bus that is down: every publish raises, and it counts the attempts."""

    def __init__(self) -> None:
        self.attempts = 0

    async def publish(self, run_id: str, event: AgentEvent) -> None:
        self.attempts += 1
        raise ConnectionError("the event bus is unreachable")


class BlockingAgentRuntime:
    """A runtime whose stream never ends, so a test can cancel a run that is in flight."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.final_output = "an answer no cancelled run produced"

    async def stream(self, agent: Any, user_input: str) -> AsyncIterator[AgentEvent]:
        self.started.set()
        await asyncio.Event().wait()
        yield  # pragma: no cover  makes this an async generator function


def make_agent(status: str = "active") -> Agent:
    return Agent(
        id="0192f0c0-0000-7000-8000-000000000060",
        name="support",
        objective="answer questions about orders",
        status=status,
    )


def make_pair(agent: Agent | None = None) -> tuple[InMemoryRuns, RecordingBus]:
    """A store and a bus sharing one journal, so a test can read their interleaving."""
    journal: Journal = []
    return InMemoryRuns(agent or make_agent(), journal), RecordingBus(journal)


def sample_events() -> list[AgentEvent]:
    return [
        AgentEvent(
            type=StepType.TEXT,
            iteration=1,
            payload={"text": "Let me look that up."},
            usage=Usage(input_tokens=10, output_tokens=5),
        ),
        AgentEvent(type=StepType.TOOL_CALL, iteration=1, payload={"tool_name": "get_order"}),
        AgentEvent(type=StepType.TOOL_RESULT, iteration=1, payload={"content": "delivered"}),
    ]


async def test_persists_every_event_as_a_step_in_order() -> None:
    events = sample_events()
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(events))

    await executor.execute("run-1")

    assert store.steps == events


async def test_publishes_every_event_on_the_bus_in_order() -> None:
    events = sample_events()
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(events))

    await executor.execute("run-1")

    assert bus.published == events


async def test_a_step_is_durable_before_it_is_published() -> None:
    """The record of truth leads the live view, never the other way round.

    Published first, an event reaches the operator's open timeline before anything has
    written it down — and a process that dies in between leaves them looking at a step
    the run's history does not contain, with nothing to reconcile it against.
    """
    events = sample_events()
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(events))

    await executor.execute("run-1")

    assert store.journal == [(action, event) for event in events for action in ("step", "publish")]


async def test_accumulates_usage() -> None:
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert store.usage.input_tokens == 10
    assert store.usage.output_tokens == 5


async def test_finishes_succeeded_with_final_output() -> None:
    """A run that succeeded also passed through ``running`` on its way there.

    Asserted here because nothing else does: the refusal tests only check that the
    transition did *not* happen, and ``finish`` overwrites the status afterwards either
    way — so an executor that never marked the run running would still end it succeeded,
    while the operator watched a run sit in ``pending`` until its answer appeared.
    """
    store, bus = make_pair()
    executor = RunExecutor(
        store=store,
        bus=bus,
        runtime=FakeAgentRuntime(sample_events(), final_output="It was delivered on the 3rd."),
    )

    await executor.execute("run-1")

    assert store.marked_running is True
    assert store.status is RunStatus.SUCCEEDED
    assert store.output == "It was delivered on the 3rd."
    assert store.error is None


async def test_paused_agent_is_refused_without_running() -> None:
    store, bus = make_pair(make_agent(status="paused"))
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert store.marked_running is False
    assert store.status is RunStatus.FAILED
    assert store.error == "agent_paused"
    assert store.steps == []


async def test_agent_in_a_status_that_is_not_active_is_refused_too() -> None:
    """The gate is a refusal, so it fails closed on a status it has never heard of.

    ``Agent.status`` is a two-member literal today and Pydantic enforces it on
    construction — but not on assignment, which is what lets this test stand in for the
    day a third status is added. An equality test against ``paused`` would start running
    those agents; this one keeps refusing until someone decides otherwise.
    """
    agent = make_agent()
    agent.status = "archived"
    store, bus = make_pair(agent)
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert store.marked_running is False
    assert store.steps == []


async def test_iteration_limit_finishes_as_exhausted_not_failed() -> None:
    store, bus = make_pair()
    executor = RunExecutor(
        store=store,
        bus=bus,
        runtime=RaisingAgentRuntime(IterationLimitExceeded("reached the ceiling of 15 iterations")),
    )

    await executor.execute("run-1")

    assert store.status is RunStatus.EXHAUSTED


async def test_unexpected_error_still_writes_terminal_state() -> None:
    """Invariant I3: no run is left in ``running`` by a failure this code saw."""
    store, bus = make_pair()
    executor = RunExecutor(
        store=store, bus=bus, runtime=RaisingAgentRuntime(RuntimeError("the provider hung up"))
    )

    await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert store.error is not None
    assert "the provider hung up" in store.error


async def test_error_names_the_exception_type_when_there_is_no_message() -> None:
    """``str(RuntimeError())`` is the empty string — falsy, and blank in the timeline.

    A run marked failed whose recorded error reads as "no error" is worse than one with
    an ugly error: the operator is told the run failed and given nothing that failed.
    """
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=RaisingAgentRuntime(RuntimeError()))

    await executor.execute("run-1")

    assert store.error == "RuntimeError: "


async def test_bus_failure_does_not_fail_a_run_whose_work_is_already_durable() -> None:
    """Redis carries the live view; the database is the record. Losing a frame is cheap.

    Every step is committed before the publish is attempted, so a bus that propagated its
    failure would end a completed run as failed and throw away an answer the run had
    already produced and stored.
    """
    events = sample_events()
    store = InMemoryRuns(make_agent())
    bus = BrokenBus()
    executor = RunExecutor(
        store=store, bus=bus, runtime=FakeAgentRuntime(events, final_output="It was delivered.")
    )

    await executor.execute("run-1")

    assert store.status is RunStatus.SUCCEEDED
    assert store.output == "It was delivered."
    assert store.steps == events
    # Attempted on every event, not abandoned after the first refusal: the bus may come
    # back, and the run would otherwise go dark on the operator for the rest of its life.
    assert bus.attempts == len(events)


async def test_cancelling_a_run_records_cancelled_and_re_raises() -> None:
    """A cancelled run ends ``cancelled``, and the cancellation keeps travelling.

    Driven through a real ``Task.cancel()`` rather than a runtime that raises
    ``CancelledError`` by itself, because both halves of the claim are asyncio's: the
    exception is delivered into the ``await`` inside the stream, and whoever cancelled
    the task must still see the task end cancelled. Swallowed, it reports a run that
    stopped on its own — and leaves the canceller waiting on a task that never answers.
    """
    store, bus = make_pair()
    runtime = BlockingAgentRuntime()
    executor = RunExecutor(store=store, bus=bus, runtime=runtime)

    task = asyncio.create_task(executor.execute("run-1"))
    await runtime.started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert store.status is RunStatus.CANCELLED
    assert store.output is None


async def test_a_base_exception_leaves_the_run_failed_rather_than_succeeded() -> None:
    """The default terminal state is the failure nothing accounted for.

    ``KeyboardInterrupt`` matches no ``except`` clause in the executor, so it reaches the
    ``finally`` carrying whatever the status started as. Started as ``succeeded``, a run
    killed halfway through is recorded as having answered — with an empty answer.
    """
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=RaisingAgentRuntime(KeyboardInterrupt()))

    with pytest.raises(KeyboardInterrupt):
        await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert store.output is None
    assert store.error
