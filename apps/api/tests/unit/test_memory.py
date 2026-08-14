"""Tests for the summariser: what it refuses to learn from, and what it refuses to overwrite.

Two of these matter more than the rest.

*Eligibility.* Only a successful run teaches anything. A failed run's transcript is a record
of what did not work, and writing it into the prompt of every later run is how an agent
learns to repeat a mistake — the summary is read on every call, so a bad one is not a bad run,
it is a bad agent from then on.

*The optimistic lock.* Two runs of one agent finishing seconds apart produce two summarisers
reading the same summary and writing back seconds later. Unconditional, the second write
replaces a summary built from more runs than its own, and nothing reports the loss.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from enxame.domain.models import MEMORY_MAX_CHARS
from enxame.services.memory import (
    MemoryOutcome,
    MemorySource,
    Summary,
    update_agent_memory,
)


def a_source(**overrides) -> MemorySource:
    fields = {
        "agent_id": "agent-1",
        "provider": "google",
        "summary": "The customer prefers email.",
        "summary_runs": 3,
        "run_input": "where is order 42?",
        "run_output": "It was delivered on the 3rd.",
    }
    fields.update(overrides)
    return MemorySource(**fields)


class FakeStore:
    def __init__(self, source: MemorySource | None, saved: bool = True) -> None:
        self._source = source
        self._saved = saved
        self.written: list[tuple[str, str, int]] = []
        self.charged: list[Decimal] = []

    async def source(self, run_id: str) -> MemorySource | None:
        return self._source

    async def save(self, agent_id: str, summary: str, expected_runs: int) -> bool:
        self.written.append((agent_id, summary, expected_runs))
        return self._saved

    async def charge(self, run_id: str, cost_cents: Decimal) -> None:
        self.charged.append(cost_cents)


class FakeBuilder:
    def __init__(self, text: str = "The customer prefers email. Order 42 was delivered.") -> None:
        self.text = text
        self.calls: list[dict] = []

    async def summarise(
        self, *, provider: str, current: str | None, run_input: str, run_output: str
    ) -> Summary:
        self.calls.append(
            {
                "provider": provider,
                "current": current,
                "run_input": run_input,
                "run_output": run_output,
            }
        )
        return Summary(text=self.text, cost_cents=Decimal("0.02"))


class BrokenBuilder:
    async def summarise(self, **_: object) -> Summary:
        raise RuntimeError("the provider refused the request")


async def test_a_successful_run_produces_a_new_summary() -> None:
    store = FakeStore(a_source())
    builder = FakeBuilder()

    outcome = await update_agent_memory("run-1", store=store, builder=builder)

    assert outcome is MemoryOutcome.WRITTEN
    assert store.written == [("agent-1", builder.text, 3)]


async def test_the_summariser_reads_the_current_memory_as_well_as_the_run() -> None:
    """Incremental, not a fresh summary of one run.

    Given only the latest run, every summary would forget everything learned before it — and
    the column would be a log of the last execution wearing the name of a memory.
    """
    builder = FakeBuilder()

    await update_agent_memory("run-1", store=FakeStore(a_source()), builder=builder)

    assert builder.calls[0]["current"] == "The customer prefers email."
    assert builder.calls[0]["run_input"] == "where is order 42?"
    assert builder.calls[0]["run_output"] == "It was delivered on the 3rd."


async def test_the_summariser_runs_on_the_agents_own_provider() -> None:
    """The cheap model of *this agent's* provider (Task 4), not one named globally.

    Pinning it to one vendor would leave a deployment holding the other key with no memory at
    all, failing for a reason nothing in the agent's configuration explains.
    """
    builder = FakeBuilder()

    await update_agent_memory(
        "run-1", store=FakeStore(a_source(provider="anthropic")), builder=builder
    )

    assert builder.calls[0]["provider"] == "anthropic"


async def test_a_run_that_teaches_nothing_is_not_summarised() -> None:
    """``None`` from the store covers every ineligible case at once — a run that failed,
    an agent with memory switched off, a run whose agent is gone."""
    store = FakeStore(None)
    builder = FakeBuilder()

    outcome = await update_agent_memory("run-1", store=store, builder=builder)

    assert outcome is MemoryOutcome.SKIPPED
    assert store.written == []
    assert builder.calls == []


async def test_a_summary_is_written_against_the_count_it_was_built_from() -> None:
    """The optimistic lock, asserted as the number that travels with the write.

    Two summarisers finishing at once both read run count 3; whichever writes second is
    refused, because the row now says 4. Written unconditionally, the loser would replace a
    summary built from more runs than its own.
    """
    store = FakeStore(a_source(summary_runs=7))

    await update_agent_memory("run-1", store=store, builder=FakeBuilder())

    assert store.written[0][2] == 7


async def test_a_lost_race_is_reported_so_the_caller_can_try_again() -> None:
    """Not a failure: the other summariser's write is good, and this one is merely stale.

    The caller requeues, and the retry reads the summary that won — which is how the run this
    task was fired for still ends up represented.
    """
    store = FakeStore(a_source(), saved=False)

    outcome = await update_agent_memory("run-1", store=store, builder=FakeBuilder())

    assert outcome is MemoryOutcome.CONFLICT


async def test_the_summary_is_truncated_on_the_way_in() -> None:
    """The prompt asks for 2000 characters; asking is not binding.

    This block is read on every call of every run, so a summary that crept past the ceiling
    would be paid for indefinitely — the one place in this system where a single bad row
    costs money for ever.
    """
    store = FakeStore(a_source())

    await update_agent_memory(
        "run-1", store=store, builder=FakeBuilder(text="x" * (MEMORY_MAX_CHARS + 500))
    )

    assert len(store.written[0][1]) == MEMORY_MAX_CHARS


async def test_a_blank_summary_is_not_written_over_a_real_one() -> None:
    """A model that answered with nothing is a failed summarisation, not a cleared memory.

    Written through, it would erase everything the agent had learned, with no error anywhere
    and the next run behaving as though it had never run before.
    """
    store = FakeStore(a_source())

    outcome = await update_agent_memory("run-1", store=store, builder=FakeBuilder(text="   "))

    assert outcome is MemoryOutcome.SKIPPED
    assert store.written == []


async def test_the_summarisers_cost_lands_on_the_run_that_caused_it() -> None:
    """§5.3: attributed to the source run rather than to a table of its own.

    It is a real cost of executing that run — the agent would not have been summarised
    otherwise — and putting it on the row keeps the monthly aggregate right with no second
    place to add up.
    """
    store = FakeStore(a_source())

    await update_agent_memory("run-1", store=store, builder=FakeBuilder())

    assert store.charged == [Decimal("0.02")]


async def test_the_cost_is_charged_even_when_the_write_lost_the_race() -> None:
    """The tokens were spent. A conflict is about which summary is kept, not about the bill."""
    store = FakeStore(a_source(), saved=False)

    await update_agent_memory("run-1", store=store, builder=FakeBuilder())

    assert store.charged == [Decimal("0.02")]


async def test_a_provider_that_refused_leaves_the_previous_summary_alone() -> None:
    """Non-fatal, and the failure is what the caller retries on.

    The run itself is already finished and correct; a summariser that raised out of this
    function would turn a successful run into a failed task in the log, which is the wrong
    thing to page anybody about.
    """
    store = FakeStore(a_source())

    with pytest.raises(RuntimeError):
        await update_agent_memory("run-1", store=store, builder=BrokenBuilder())

    assert store.written == []
    assert store.charged == []
