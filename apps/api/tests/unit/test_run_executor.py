"""Tests for the executor that drives one run from a stored row to a terminal state.

The doubles here record what the executor asked for, never what a real store would have
computed for itself. Step ordinals are the case that matters: the database assigns them
inside the INSERT that appends the step, so a double that numbered its own steps would let
a test assert ``[1, 2, 3]`` and prove only that the double can count. The executor does now
handle them — it stamps the one the store answered onto the event it publishes — which is
why the double hands out numbers that start nowhere near one: what is under test is that
the executor forwards the store's answer, and a sequence beginning at 1 is exactly the one
a reader counting for itself would have invented.

Most of what follows is about how a run *ends*. Every other component reads the terminal
state back — the API, the SSE stream, the operator's list of runs — and a run that ended
one way while recording another is a lie that outlives the process that told it.
"""

from __future__ import annotations

import asyncio
import itertools
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from structlog.testing import capture_logs

from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.models import Agent, RunStatus, Subagent
from enxame.graph.builder import IterationLimitExceeded
from enxame.services.run_executor import RunExecutor
from tests.fakes import FakeAgentRuntime, RaisingAgentRuntime

Journal = list[tuple[str, AgentEvent]]

# The first ordinal the store double hands out. Far from 1 so that an executor numbering
# the steps for itself cannot produce the same sequence by accident.
FIRST_ORDINAL = 41


class InMemoryRuns:
    """Stands in for the run store, keeping every write in memory."""

    def __init__(
        self, agent: Agent, journal: Journal | None = None, *, claimable: bool = True
    ) -> None:
        self.agent = agent
        self.journal: Journal = [] if journal is None else journal
        self.status = RunStatus.PENDING
        self.output: str | None = None
        self.error: str | None = None
        # ``claimable`` is the store's answer; ``claimed`` is what the executor got out of
        # it. Both are needed: a run that could not be claimed and a run that was never
        # claimed look identical from the outside.
        self.claimable = claimable
        self.claimed = False
        # A counter rather than a flag, because a lost claim has to leave the row *not
        # written to at all* — and ``finish`` overwrites ``status`` on every path, so by
        # the time the executor returns a run refused before it started looks exactly like
        # one that started and then failed.
        self.finish_calls = 0
        self.priced_with: list[str] = []
        self.steps: list[AgentEvent] = []
        # What each step was written under, in step order. ``None`` for a run's own steps.
        self.parents: list[uuid.UUID | None] = []
        self.usage = Usage()
        # Deliberately not starting at 1: see the module docstring.
        self._ordinals = itertools.count(FIRST_ORDINAL)

    async def load(self, run_id: str) -> tuple[Agent, str]:
        return self.agent, "where is order 42?"

    async def claim(self, run_id: str) -> bool:
        if not self.claimable:
            return False
        self.claimed = True
        self.status = RunStatus.RUNNING
        return True

    async def add_step(
        self, run_id: str, event: AgentEvent, parent_step_id: uuid.UUID | None = None
    ) -> tuple[int, uuid.UUID]:
        self.steps.append(event)
        self.parents.append(parent_step_id)
        self.journal.append(("step", event))
        # A key of the double's own, because the real one is assigned by the INSERT. What
        # matters is that it is *this* row's: an executor that handed a child the wrong
        # parent would still produce a well-formed tree, of the wrong shape.
        return next(self._ordinals), uuid.uuid4()

    async def accumulate_usage(self, run_id: str, event: AgentEvent, model: str) -> None:
        self.usage.input_tokens += event.usage.input_tokens
        self.usage.output_tokens += event.usage.output_tokens
        # Recorded because pricing depends on it: the store cannot price tokens without
        # being told which model produced them, and the executor is the only thing that
        # knows. A double that ignored the argument would let a regression through silently.
        self.priced_with.append(model)

    async def finish(
        self, run_id: str, status: RunStatus, output: str | None = None, error: str | None = None
    ) -> None:
        self.finish_calls += 1
        self.status = status
        self.output = output
        self.error = error


class UnloadableRuns(InMemoryRuns):
    """A store whose run cannot be loaded — a deleted run, or an agent row that is gone."""

    def __init__(self, error: Exception) -> None:
        super().__init__(make_agent())
        self._error = error

    async def load(self, run_id: str) -> tuple[Agent, str]:
        raise self._error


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

    async def stream(
        self, agent: Any, user_input: str, run_id: str, *, messages: list[Any] | None = None
    ) -> AsyncIterator[AgentEvent]:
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

    # Compared on the payloads rather than the events: what goes onto the bus is the event
    # with the stored step's ordinal stamped on, which the test below is about.
    assert [event.payload for event in bus.published] == [event.payload for event in events]


async def test_the_published_event_carries_the_ordinal_the_store_assigned() -> None:
    """The live stream's deduplication key, and it has to be the database's number.

    An SSE reader merges the run's stored history with this bus, and a step written before
    it read the history and published after its subscription went live arrives twice. The
    ordinal the INSERT computed is the only key that tells the copy from a new step: a
    count kept by the reader — ``len(list_steps())``, which the draft of the route used —
    diverges from the maximum for ever after one rejected insert or one deleted row, and
    would then deduplicate against numbers that describe nothing.
    """
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert [event.ordinal for event in bus.published] == [41, 42, 43]


async def test_the_event_the_runtime_yielded_is_not_changed_by_the_publish() -> None:
    """The ordinal is stamped onto a copy, and the store saw the event before it existed.

    The event belongs to the runtime that yielded it and the store has already written its
    own reading of it; a stamp applied in place would make what was stored depend on which
    side happened to look first — and would put a number on the runtime's object that the
    runtime has no way to have meant.
    """
    events = sample_events()
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(events))

    await executor.execute("run-1")

    assert [event.ordinal for event in events] == [None, None, None]
    assert [event.ordinal for event in store.steps] == [None, None, None]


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

    # On the payloads, because the published event is a copy carrying the stored step's
    # ordinal — the identity that survives both sides is what the event said.
    assert [(action, event.payload) for action, event in store.journal] == [
        (action, event.payload) for event in events for action in ("step", "publish")
    ]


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
    way — so an executor that never claimed the run would still end it succeeded, while
    the operator watched a run sit in ``pending`` until its answer appeared.
    """
    store, bus = make_pair()
    executor = RunExecutor(
        store=store,
        bus=bus,
        runtime=FakeAgentRuntime(sample_events(), final_output="It was delivered on the 3rd."),
    )

    await executor.execute("run-1")

    assert store.claimed is True
    assert store.status is RunStatus.SUCCEEDED
    assert store.output == "It was delivered on the 3rd."
    assert store.error is None


async def test_the_store_is_told_which_model_produced_the_tokens() -> None:
    """Pricing needs the model, and the run's row carries only ``agent_id``.

    The executor is the one component that already holds the agent, so it is the cheap place
    to answer from — the alternative is one extra query per step, on every run, to re-fetch a
    value it loaded before the run began. Asserted per event because that is the granularity
    the cost is accumulated at.
    """
    store, bus = make_pair(make_agent())
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert store.priced_with == [store.agent.model] * len(sample_events())


async def test_the_runtime_is_told_which_run_it_is_executing() -> None:
    """The executor is the only thing that knows, so it is the only thing that can say.

    Everything downstream — the graph, the dispatcher, ``transform`` resolving
    ``source_step`` — reads the id from here. Passed wrong, or not passed at all, a tool
    would read a different run's steps and answer from them without anything looking odd.
    """
    store, bus = make_pair()
    runtime = FakeAgentRuntime(sample_events())
    executor = RunExecutor(store=store, bus=bus, runtime=runtime)

    await executor.execute("run-1")

    assert runtime.streamed == [("where is order 42?", "run-1")]


async def test_a_run_this_delivery_did_not_win_is_not_executed() -> None:
    """A second delivery of the same run does nothing at all.

    Celery redelivers — ``task_acks_late`` returns the task of a worker that was killed,
    and a broker may repeat a message on its own. Executed twice, a run appends a second
    history to the first and is charged to the provider twice, and the operator reading it
    back cannot tell which half is which.
    """
    store, bus = make_pair()
    store.claimable = False
    runtime = FakeAgentRuntime(sample_events())
    executor = RunExecutor(store=store, bus=bus, runtime=runtime)

    await executor.execute("run-1")

    assert store.steps == []
    assert bus.published == []


async def test_a_lost_claim_writes_nothing_to_the_run() -> None:
    """Refusing means refusing to write, too.

    The run the second delivery lost to may already be finished — that is the ordinary
    case, a redelivery arriving after the first worker got through it. A refusal that
    still recorded a terminal state would replace that run's answer with a failure, which
    is worse than the duplicate execution it was meant to prevent.
    """
    store, bus = make_pair()
    store.claimable = False
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert store.finish_calls == 0
    assert store.status is RunStatus.PENDING


async def test_a_run_that_cannot_be_loaded_is_finished_and_the_failure_re_raised() -> None:
    """Loading happens before the run is this executor's, and it is the one gap in I3.

    A run whose agent row is gone would otherwise stay ``pending`` for ever with nothing
    left to terminate it — and ``pending`` is indistinguishable from a run that is merely
    waiting for a worker, so nobody would ever look. The exception keeps travelling so the
    worker's log shows it too.
    """
    store = UnloadableRuns(LookupError("agent not found: 0192f0c0"))
    executor = RunExecutor(store=store, bus=RecordingBus(), runtime=FakeAgentRuntime([]))

    with pytest.raises(LookupError):
        await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert store.error is not None
    assert "agent not found" in store.error


async def test_paused_agent_is_refused_after_the_run_is_claimed() -> None:
    """Claimed first, then refused — not the other way round.

    The refusal is a write, and a write to a run this delivery does not own can land on a
    run another delivery already finished: an agent paused between the two would replace a
    completed run's answer with ``agent_paused``. Claiming first makes every write below
    the claim one this delivery is entitled to make. The cost is that a refused run passes
    through ``running`` on its way to ``failed``, which is what actually happened to it.
    """
    store, bus = make_pair(make_agent(status="paused"))
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert store.claimed is True
    assert store.status is RunStatus.FAILED
    assert store.error == "agent_paused"
    assert store.steps == []


async def test_an_archived_agent_is_refused_and_the_run_says_which_refusal() -> None:
    """The day the gate was written for. It refused ``archived`` before the status existed —
    ``!= "active"``, never ``== "paused"`` — and Phase 4 added only the word it records.

    That word matters because it is what somebody reads on the failed run: ``agent_paused``
    on an archived agent sends them looking for a pause nobody applied, and the two have
    different repairs — one is resumed, the other was put away on purpose.
    """
    store, bus = make_pair(make_agent(status="archived"))
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert store.error == "agent_archived"
    assert store.steps == []


async def test_a_status_this_version_has_never_heard_of_is_still_refused() -> None:
    """The gate fails closed. A status nobody has defined stops the run rather than starting
    it, and is reported with the word for a pause — which is the conservative half of the
    answer, since whoever added it has not said what it means yet."""
    agent = make_agent()
    agent.status = "over_budget"
    store, bus = make_pair(agent)
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert store.error == "agent_paused"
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


class TimeLimitReached(Exception):
    """Stands in for Celery's ``SoftTimeLimitExceeded``.

    A local class rather than the real one, and that is the assertion as much as the set-up:
    this module may not import Celery — the type reaches the executor as a constructor
    argument, from the worker's composition root — so a test that imported it would be
    proving the opposite of what the design says.
    """


async def test_the_soft_time_limit_is_recorded_under_its_own_code() -> None:
    """The code the design names (§5.6), which Phase 1 could not produce.

    ``SoftTimeLimitExceeded`` derives from ``Exception``, so the broad handler caught it
    first and wrote the exception's type name instead — ``soft_time_limit_exceeded`` appeared
    in no row anywhere. What fixes it is the clause's *order*, and the clause only exists
    when the type is injected.
    """
    store, bus = make_pair()
    executor = RunExecutor(
        store=store,
        bus=bus,
        runtime=RaisingAgentRuntime(TimeLimitReached("the run outlived its limit")),
        soft_time_limit_exceptions=(TimeLimitReached,),
    )

    await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert store.error == "soft_time_limit_exceeded"


async def test_an_executor_told_of_no_interrupt_types_treats_one_as_any_other_failure() -> None:
    """``except ()`` matches nothing, so an executor built outside the worker is unchanged.

    That is the whole reason the default is empty rather than a sentinel: every test and
    every non-worker caller keeps the behaviour it had.
    """
    store, bus = make_pair()
    executor = RunExecutor(
        store=store, bus=bus, runtime=RaisingAgentRuntime(TimeLimitReached("no handler here"))
    )

    await executor.execute("run-1")

    assert store.status is RunStatus.FAILED
    assert store.error is not None
    assert "TimeLimitReached" in store.error


# --- Nesting a delegation's steps, which is the executor's half of D1 ------------------


def delegation_events() -> list[AgentEvent]:
    """A coordinator's delegation, one step of the subagent's, and the result.

    The subagent's step names the *call*, not a row: the runtime has no ids, which is the
    whole reason this translation happens here.
    """
    return [
        AgentEvent(
            type=StepType.DELEGATION,
            iteration=1,
            payload={"alias": "clima", "subagent_id": "sub-1", "tool_use_id": "call-clima"},
        ),
        AgentEvent(
            type=StepType.TEXT,
            iteration=1,
            payload={"text": "It is 22 degrees."},
            usage=Usage(input_tokens=100, output_tokens=20),
            parent_ref="call-clima",
            model="claude-haiku-4-5",
        ),
        AgentEvent(
            type=StepType.DELEGATION_RESULT,
            iteration=1,
            payload={"alias": "clima", "output": "It is 22 degrees.", "steps": 1},
        ),
    ]


async def test_a_subagent_s_step_is_written_under_the_delegation_that_caused_it() -> None:
    """``parent_ref`` names a tool call; ``parent_step_id`` is a foreign key to a row. This
    executor is the only thing that sees both, which is why the translation lives here."""
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(delegation_events()))

    await executor.execute("run-1")

    delegation = bus.published[0]
    assert store.parents == [None, delegation.id, None]
    assert delegation.id is not None


async def test_a_published_step_carries_the_key_it_was_stored_under() -> None:
    """The ordinal orders and deduplicates; the id is what a child points at, so a timeline
    building the tree from the live bus needs it on the frame as well as in the table."""
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    await executor.execute("run-1")

    assert all(event.id is not None for event in bus.published)
    assert len({event.id for event in bus.published}) == len(bus.published)


async def test_a_subagent_s_tokens_are_priced_at_the_subagent_s_model() -> None:
    """D9. The delegation's cost is added to this run (§5.2), but at the rate that was
    actually charged — a subagent on a cheaper model billed at the coordinator's is a figure
    the provider never sent, in the direction that makes the §5.5 ceiling not hold."""
    store, bus = make_pair()
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(delegation_events()))

    await executor.execute("run-1")

    assert store.priced_with == [
        "gemini-3.5-flash",
        "claude-haiku-4-5",
        "gemini-3.5-flash",
    ]


async def test_an_unpriced_subagent_model_is_reported_as_well_as_the_agent_s() -> None:
    """The coordinator's model being priced is exactly what would make the gap look fine."""
    agent = make_agent().model_copy(
        update={
            "subagents": [
                Subagent(
                    alias="clima",
                    task_hint="Weather.",
                    agent=Agent(
                        id="0192f0c0-0000-7000-8000-000000000061",
                        name="meteorologista",
                        objective="Answer about the weather.",
                        model="a-model-nobody-priced",
                    ),
                )
            ]
        }
    )
    store, bus = make_pair(agent)
    executor = RunExecutor(store=store, bus=bus, runtime=FakeAgentRuntime(sample_events()))

    with capture_logs() as logs:
        await executor.execute("run-1")

    unpriced = [entry for entry in logs if entry["event"] == "run.model_not_priced"]
    assert [entry["model"] for entry in unpriced] == ["a-model-nobody-priced"]


async def test_executor_passes_messages_to_runtime() -> None:
    store, bus = make_pair(make_agent())
    runtime = FakeAgentRuntime(sample_events())
    executor = RunExecutor(store=store, bus=bus, runtime=runtime)

    dummy_messages = [{"role": "user", "content": "hello"}]
    await executor.execute("run-1", messages=dummy_messages)

    assert runtime.last_messages == dummy_messages
