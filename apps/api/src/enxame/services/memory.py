"""Memory: what an agent carries from one run into the next (spec §5.3).

A successful run ends, and a cheap model is asked to fold what happened into the summary the
agent already had. The result is one column, read back into every later system prompt.

**Only successful runs.** A failed run's transcript is a record of what did not work, and
writing it into the prompt of every subsequent run is how an agent learns to repeat a
mistake. The summary is read on every call, so a bad one is not a bad run — it is a bad agent
until somebody notices and resets it.

**The write is conditional, and that is the whole concurrency design.** Two runs of one agent
finishing seconds apart produce two summarisers that read the same summary and write back at
about the same time. ``save`` names the run count it read; the store's UPDATE matches on it,
so exactly one lands and the other is told it lost. The loser requeues and reads the version
that won — which is how the run it was fired for still ends up represented.

**Nothing here is on the critical path (I4).** The run is finished and committed before this
task is even published, and a summariser that fails leaves the previous summary in place. The
one thing it must never do is reach back and change the run's outcome.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

import structlog

from enxame.domain.models import MEMORY_MAX_CHARS

logger = structlog.get_logger(__name__)


class MemoryOutcome(StrEnum):
    """What happened, in the vocabulary the caller decides to retry on."""

    WRITTEN = "written"
    # Nothing to learn from, or nothing worth writing. Not an error and not worth retrying.
    SKIPPED = "skipped"
    # Another summariser got there first. Worth retrying, and only this one is.
    CONFLICT = "conflict"


@dataclass(frozen=True, slots=True)
class MemorySource:
    """Everything the summariser reads, gathered in one query.

    The agent's provider travels with it because the summariser runs on *that* provider's
    cheap model (Task 4): a deployment holding one key would otherwise have no memory at all,
    failing for a reason nothing in the agent's configuration explains.
    """

    agent_id: str
    provider: str
    summary: str | None
    summary_runs: int
    run_input: str
    run_output: str


@dataclass(frozen=True, slots=True)
class Summary:
    """A new summary and what it cost to produce."""

    text: str
    cost_cents: Decimal


class MemoryBuilder(Protocol):
    """The summarisation strategy (§5.3), behind a protocol so it can be replaced.

    Concatenation, or extraction of vectorised facts, is another implementation rather than a
    rewrite of this module.
    """

    async def summarise(
        self, *, provider: str, current: str | None, run_input: str, run_output: str
    ) -> Summary: ...


class MemoryStore(Protocol):
    """What this needs written down, declared beside its caller like every other port here."""

    async def source(self, run_id: str) -> MemorySource | None:
        """What to summarise, or ``None`` when there is nothing to learn from.

        One answer for every ineligible case — a run that did not succeed, an agent with
        memory switched off, a run whose agent has since been deleted — because the caller
        does the same thing with all of them, and separating them here would invite a second
        decision somewhere that has less information.
        """
        ...

    async def save(self, agent_id: str, summary: str, expected_runs: int) -> bool:
        """Store the summary if the agent is still on ``expected_runs``. ``False`` if not."""
        ...

    async def charge(self, run_id: str, cost_cents: Decimal) -> None:
        """Add the summariser's cost to the run that caused it."""
        ...


async def update_agent_memory(
    run_id: str, *, store: MemoryStore, builder: MemoryBuilder
) -> MemoryOutcome:
    """Fold one finished run into its agent's memory.

    Raises whatever the builder raises. That is deliberate: the caller is a Celery task with
    a retry policy, and a provider that refused one request is the case a second attempt
    exists for. What it does *not* do is write anything on that path — the previous summary
    survives untouched, which is the design's answer for an exhausted retry (§5.3).
    """
    source = await store.source(run_id)
    if source is None:
        logger.debug("memory.not_eligible", run_id=run_id)
        return MemoryOutcome.SKIPPED

    log = logger.bind(run_id=run_id, agent_id=source.agent_id)
    summary = await builder.summarise(
        provider=source.provider,
        current=source.summary,
        run_input=source.run_input,
        run_output=source.run_output,
    )

    text = summary.text.strip()[:MEMORY_MAX_CHARS]
    if not text:
        # A model that answered with nothing is a failed summarisation, not a cleared memory.
        # Written through, it would erase everything the agent had learned — with no error
        # anywhere, and the next run behaving as though it had never run before.
        log.warning("memory.empty_summary")
        return MemoryOutcome.SKIPPED

    saved = await store.save(source.agent_id, text, source.summary_runs)
    # Charged either way, and after the write rather than before it. The tokens were spent
    # whichever summary is kept, and a conflict is a question about which version survives,
    # not about who pays for the call.
    await store.charge(run_id, summary.cost_cents)

    if not saved:
        log.info("memory.conflict", expected_runs=source.summary_runs)
        return MemoryOutcome.CONFLICT

    log.info("memory.updated", characters=len(text))
    return MemoryOutcome.WRITTEN
