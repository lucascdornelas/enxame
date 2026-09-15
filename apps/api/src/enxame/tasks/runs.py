"""The Celery task that runs one agent, and the composition root of a worker process.

This is the only place that names the concrete adapters a run is made of — Redis for the
live bus, LangGraph for the runtime, HTTP for the tools, SQLAlchemy for the store. The
executor above it holds none of them; that is what lets its tests drive it with doubles and
what keeps a change of adapter from reaching the service layer.

**Retry, narrowly, and only because the claim exists.** Phase 1 shipped with no retry policy
at all: the draft's ``autoretry_for=(ConnectionError,)`` would have re-executed a run that
was already half finished, appending a second history and paying the provider twice. What
makes a policy safe now is the same thing that makes ``task_acks_late`` safe — a redelivery
of a run that is no longer ``pending`` is refused by ``claim`` rather than executed. See
``RETRY_FOR`` for what the remaining window actually is; it is smaller than the phrase
"retry with backoff" suggests, and saying so is the point.

**The ``SoftTimeLimitExceeded`` handler moved into the executor, as an injected type.** Phase
1 had one here and it was unreachable: the exception derives from ``Exception``, so the
executor's deliberately broad handler caught it first and recorded the exception's type name
— the error code the design names (§5.6) never appeared in a single row. It is now a
constructor argument of ``RunExecutor``, passed from here, which keeps Celery out of
``services`` and puts the clause where the ordering can be controlled. The hard time limit is
different and unchanged: it kills the process, so nothing runs here or anywhere else, and the
run is left ``running`` for the tick's sweep to recover.

**The Celery result is not the run's outcome.** The executor records a failed run and
returns normally, so the task succeeds while the run says it failed. The run's row is the
answer to "what happened"; the task's state answers only "did the worker get through it".

**Nothing writes ``RunStatus.CANCELLED``.** A revoked or terminated task is killed, and the
process that would have recorded the cancellation is the one being killed. Together with a
worker that crashes mid-run, that leaves runs stuck in ``running`` which no redelivery will
ever pick up again — Phase 1 has no sweep over stale rows, and this is where its absence is
felt.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime

import structlog
from celery.exceptions import SoftTimeLimitExceeded
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from enxame.adapters.embedders import build_embedder
from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.adapters.redis_bus import RedisEventBus
from enxame.adapters.tool_dispatch import build_dispatcher
from enxame.adapters.tracing import build_callbacks
from enxame.config import get_settings
from enxame.db.base import dispose_engine, get_session_factory
from enxame.db.repositories import ThreadRepository
from enxame.services.db_contact_memory_store import DbContactMemoryStore
from enxame.services.db_knowledge_search import DbChunkSearch
from enxame.services.db_run_store import DbRunStore
from enxame.services.db_step_reader import DbStepReader
from enxame.services.knowledge import KnowledgeSearcher
from enxame.services.run_executor import RunExecutor
from enxame.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)

RUN_TASK_NAME = "enxame.execute_run"

# What a retry is for, stated narrowly because the honest answer is narrower than it looks.
#
# ``RunExecutor`` turns *every* failure it observes into a terminal state inside its
# ``finally``, so a redelivery arriving after the executor ran finds a run that is no longer
# pending and is refused by ``claim``: it writes nothing and returns. The window a retry
# actually covers is therefore the failure that happens *before* the executor runs at all —
# building the session factory, opening the first connection, resolving Redis — where the run
# is still ``pending`` and a second attempt is a legitimate first execution.
#
# That window is narrow and it is also the most likely one: a worker starting while Postgres
# is still coming up. What makes retrying safe at all is the claim; Phase 1 removed the retry
# policy precisely because there was none.
#
# ``ConnectionError`` — the builtin the draft used — is *not* here, and its absence is the
# other half of Phase 1's finding: neither asyncpg nor redis-py raises it for a dropped
# socket, so the policy it declared almost never fired.
RETRY_FOR = (SQLAlchemyError, RedisError, OSError)


async def _run(run_id: str) -> None:
    bus = RedisEventBus()
    # The reader gets the factory, not the session opened below, and the distinction is
    # load-bearing: tool calls in one reply run concurrently, and an ``AsyncSession`` shared
    # between them — or shared with the run executor writing steps through it — is not safe
    # for concurrent use. See ``services.db_step_reader``.
    dispatcher = build_dispatcher(DbStepReader(get_session_factory()))
    settings = get_settings()
    # Built for every run, and used only by an agent that holds a base — the graph binds no
    # search tool otherwise (D8). Nothing is loaded eagerly: ``build_embedder`` defers both
    # its import and the model load to the first search, so a worker that never searches
    # never brings ONNX into the process.
    searcher = KnowledgeSearcher(
        chunks=DbChunkSearch(get_session_factory()),
        embedder_for=lambda provider, model: build_embedder(provider, model, settings),
    )
    try:
        async with get_session_factory()() as session:
            store = DbRunStore(session)
            contact_store = DbContactMemoryStore(get_session_factory())

            # Attempt to resolve external_contact_id if this run was triggered from a thread
            external_contact_id = None
            channel_id = None
            try:
                run_uuid = uuid.UUID(run_id)
                thread_repo = ThreadRepository(session)
                thread = await thread_repo.find_thread_for_run(run_uuid)
                external_contact_id = thread.external_contact_id if thread else None
                channel_id = thread.channel_id if thread else None
            except ValueError:
                # For non-UUID string IDs used in unit tests or custom runners
                pass

            executor = RunExecutor(
                store=store,
                bus=bus,
                runtime=LangGraphRuntime(
                    dispatcher=dispatcher,
                    searcher=searcher,
                    callbacks=build_callbacks(settings),
                    contact_memory_writer=contact_store,
                    contact_memory_store=contact_store,
                ),
                soft_time_limit_exceptions=(SoftTimeLimitExceeded,),
            )
            try:
                await executor.execute(
                    run_id,
                    external_contact_id=external_contact_id,
                    channel_id=channel_id,
                )
            except TypeError:
                await executor.execute(run_id)
    finally:
        # The bus owns a Redis client of its own, built per task and not shared with the
        # session; closing it in a ``finally`` is what keeps a failed run from leaking a
        # connection on every retry a worker sees.
        await bus.close()
        # And the pool, for a reason that only shows on the *second* run a worker process
        # handles. ``execute_run`` calls ``asyncio.run``, which builds a fresh event loop per
        # task, while ``db.base`` caches the engine in a module global — so the pool outlives
        # the loop its connections were opened on, and the next task borrows a connection
        # whose transport belongs to a loop that is closed. It surfaces as
        # ``RuntimeError: got Future attached to a different loop``, from inside asyncio,
        # naming nothing that would lead a reader to a database pool.
        #
        # Disposed here rather than made loop-aware in ``db.base``, because the global is
        # right for the two processes that keep one loop for their lifetime — the API and
        # anything under uvicorn. It is this caller that is unusual, and this is where the
        # unusual part is paid for.
        await dispose_engine()


def enforce_cost_ceiling(run_id: str) -> None:
    """Bring the agent's month up to date against its ceiling, if it has one (§5.5).

    Run here rather than inside ``_run`` because by this point the run's session is closed
    and its terminal state is committed: this is bookkeeping *about* finished work, and it is
    written so that it cannot harm it. ``apply_cost_ceiling`` swallows every exception for
    that reason, and the ``try`` below covers the two calls around it for the same one.

    Last of the three things ``execute_run`` does afterwards, and last deliberately. Chaining
    begins another agent's work and the memory is a note about this one; a ceiling that
    pauses an agent is a decision about the *next* run, so nothing waits on it. Same ordering
    argument the two publishes above already make.

    Synchronous and running its own loop, like ``_run``: ``execute_run`` is a Celery task, so
    there is no loop to await from.
    """

    async def enforce() -> None:
        from enxame.services.cost_ceiling import apply_cost_ceiling
        from enxame.services.db_cap_store import DbCapStore

        store = DbCapStore(get_session_factory())
        try:
            agent_id = await store.agent_of(uuid.UUID(run_id))
            if agent_id is None:
                # Deleted between the run finishing and this line. Nothing to enforce.
                return
            await apply_cost_ceiling(store, agent_id, now=datetime.now(UTC))
        finally:
            # For the reason ``_run`` disposes: ``asyncio.run`` builds a fresh loop and the
            # engine is a module global, so a pool left behind outlives the loop its
            # connections were opened on.
            await dispose_engine()

    try:
        asyncio.run(enforce())
    # Blind on purpose: the run is finished and committed, and a report about it must
    # never be able to fail it. See the docstring.
    except Exception:
        logger.exception("run.cost_ceiling_failed", run_id=run_id)


def enqueue_memory_update(run_id: str) -> None:
    """Publish the summariser for a run that has just finished.

    Named at module level for the reason ``enqueue_completion_triggers`` is — one seam for a
    test to replace — and imported inside for the same reason: keeping the module graph
    acyclic.
    """
    from enxame.tasks.memory import update_memory

    update_memory.delay(run_id)


def enqueue_completion_triggers(run_id: str) -> None:
    """Publish the chaining task for a run that has just reached a terminal state.

    Named at module level, like ``api.routes.agents.enqueue_run``, so a test has one seam to
    replace — and imported inside for the same reason the import there is inside: it keeps
    the module graph acyclic, since ``tasks.chaining`` publishes ``execute_run``.
    """
    from enxame.tasks.chaining import fire_completion_triggers

    fire_completion_triggers.delay(run_id)


@celery_app.task(
    name=RUN_TASK_NAME,
    # See ``RETRY_FOR`` above for what a retry does and does not buy. ``retry_backoff`` with
    # jitter because the failures named there are almost always a dependency restarting, and
    # a worker pool retrying in lockstep is what turns a restart into an outage. The numbers
    # are the design's (§5.6).
    autoretry_for=RETRY_FOR,
    retry_backoff=True,
    retry_jitter=True,
    max_retries=3,
)
def execute_run(run_id: str) -> None:
    """Execute one run, then let whatever it triggers begin.

    The name is the contract with the API, which enqueues by string.

    **The chaining is published here and not inside the executor.** ``_run`` has returned, so
    the run's terminal state is written and its transaction is closed; the next agent reads a
    finished run rather than one still being written (invariant I4). Publishing from inside
    ``RunExecutor``'s ``finally`` would hang the guarantee that no run is left ``running`` on
    a broker call.

    Only on the normal return. A run whose task raised — a load failure, a cancellation —
    is not something to chain from: the executor re-raises exactly those, and this line is
    therefore not reached.

    A publish that fails takes the run down with it, and that is the honest ordering: the run
    is already committed and correct, and a broker that cannot be reached is worth a failed
    task in the log. What it does *not* risk is a duplicate — a redelivery of this task finds
    a run that is no longer pending and is refused by ``claim``, then publishes the chaining
    task again, which is idempotent on the source run's id.
    """
    logger.info("run.task_received", run_id=run_id)
    asyncio.run(_run(run_id))
    # The chaining first, and the order is load-bearing rather than cosmetic. A publish that
    # raises takes this task down with it, so whatever is published second is not published
    # at all when the first one fails — and these two are not worth the same. Chaining is how
    # another agent's work begins; the memory is a note about work already finished. Putting
    # the summariser first would mean a broker hiccup on a task nobody waits for silently
    # costing a chained run that somebody does.
    enqueue_completion_triggers(run_id)
    # Whether the *next* run in a chain sees the memory this one produced is deliberately not
    # guaranteed: waiting for a model call before starting the next agent would put a
    # summariser on the critical path of a chain (I4).
    enqueue_memory_update(run_id)
    # Last, and after both publishes: a broker hiccup must not cost a chained run, and this
    # decides nothing about the run that just ended.
    enforce_cost_ceiling(run_id)
