"""The Celery task that updates one agent's memory, and its composition root.

**Off the critical path, by construction (I4).** It is published from ``tasks.runs`` after
``execute_run`` has returned, beside the chaining task and for the same reason: the run's
terminal state is written and its transaction is closed. The run is over, and nothing this
task does may reopen it.

**Two attempts, and only two things worth attempting again** (§5.3). A conflict — another
summariser wrote first — is the one failure a retry reliably fixes, because the retry reads
the summary that won. A provider that refused one request is the other. Everything else
exhausts the retries and leaves the previous summary in place, which is the design's answer:
a memory that did not improve is a normal outcome, and a run that succeeded must not be
reported as a failure because the note-taking afterwards did not.
"""

from __future__ import annotations

import asyncio

import structlog

from enxame.adapters.memory_builder import ChatMemoryBuilder
from enxame.db.base import dispose_engine, get_session_factory
from enxame.services.db_memory_store import DbMemoryStore
from enxame.services.memory import MemoryOutcome, update_agent_memory
from enxame.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)

MEMORY_TASK_NAME = "enxame.update_agent_memory"

# One retry, so two attempts in total (§5.3).
MAX_RETRIES = 1


class MemoryConflict(Exception):
    """Another summariser wrote first. Retrying reads the version that won."""


async def _update(run_id: str) -> MemoryOutcome:
    try:
        return await update_agent_memory(
            run_id,
            store=DbMemoryStore(get_session_factory()),
            builder=ChatMemoryBuilder(),
        )
    finally:
        # For the reason ``tasks.runs`` disposes it: ``asyncio.run`` builds a fresh event loop
        # per task while ``db.base`` caches the engine in a module global, so the second run a
        # worker process handles would borrow a connection bound to a closed loop.
        await dispose_engine()


@celery_app.task(
    name=MEMORY_TASK_NAME,
    # Both the conflict and whatever the provider raised. Broad on purpose and bounded hard:
    # the alternative to retrying an unknown failure is a memory that silently stops updating
    # the first time a provider has a bad minute, and the cost of being wrong is one extra
    # cheap-model call against a task nothing waits on.
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_jitter=True,
    max_retries=MAX_RETRIES,
)
def update_memory(run_id: str) -> None:
    """Fold one finished run into its agent's memory. The name is the enqueuing contract."""
    outcome = asyncio.run(_update(run_id))
    if outcome is MemoryOutcome.CONFLICT:
        # Raised rather than returned, because the retry policy above is the thing that knows
        # how many attempts are allowed — and because a conflict is genuinely unfinished work,
        # not a task that completed with an uninteresting result.
        raise MemoryConflict(f"another summariser updated the agent first: run {run_id}")
    logger.info("memory.task_done", run_id=run_id, outcome=str(outcome))
