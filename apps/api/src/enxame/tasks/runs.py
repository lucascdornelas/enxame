"""The Celery task that runs one agent, and the composition root of a worker process.

This is the only place that names the concrete adapters a run is made of — Redis for the
live bus, LangGraph for the runtime, HTTP for the tools, SQLAlchemy for the store. The
executor above it holds none of them; that is what lets its tests drive it with doubles and
what keeps a change of adapter from reaching the service layer.

**No retry.** The draft declared ``autoretry_for=(ConnectionError,)``, and that builtin is
what a dropped socket to Postgres or Redis raises — mid-run, which is when a long run is
most likely to be half finished. A retry is a second execution, and a second execution of a
run that already produced steps would append a second history and pay the provider for it
again. What replaces it is the executor's claim: the run has to be *pending* for a delivery
to take it, so a redelivery — from a retry, from a broker, from ``task_acks_late`` after a
worker was killed — is refused rather than run twice. A transient connection error now ends
the run as ``failed``, which is a real cost: the run has to be resubmitted, by a human. It
buys the guarantee that a run executes at most once, and it is the executor's job to make
sure the failure is recorded rather than silent.

**No ``SoftTimeLimitExceeded`` handler.** The draft had one here and it was unreachable:
the exception derives from ``Exception``, so ``RunExecutor``'s deliberately broad handler
catches it inside the run and records the run as failed, naming the exception type in the
error. Catching it a second time out here would only be reached if the executor stopped
catching it. The hard time limit is different — it kills the process, so nothing runs here
or anywhere else, and the run is left ``running``.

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

import structlog

from enxame.adapters.http_tool import HttpToolExecutor
from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.adapters.redis_bus import RedisEventBus
from enxame.adapters.tool_dispatch import ToolDispatcher
from enxame.db.base import dispose_engine, get_session_factory
from enxame.domain.models import ToolKind
from enxame.services.db_run_store import DbRunStore
from enxame.services.run_executor import RunExecutor
from enxame.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)

RUN_TASK_NAME = "enxame.execute_run"


async def _run(run_id: str) -> None:
    bus = RedisEventBus()
    dispatcher = ToolDispatcher(executors={ToolKind.HTTP: HttpToolExecutor()})
    try:
        async with get_session_factory()() as session:
            store = DbRunStore(session)
            executor = RunExecutor(
                store=store, bus=bus, runtime=LangGraphRuntime(dispatcher=dispatcher)
            )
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


def enqueue_completion_triggers(run_id: str) -> None:
    """Publish the chaining task for a run that has just reached a terminal state.

    Named at module level, like ``api.routes.agents.enqueue_run``, so a test has one seam to
    replace — and imported inside for the same reason the import there is inside: it keeps
    the module graph acyclic, since ``tasks.chaining`` publishes ``execute_run``.
    """
    from enxame.tasks.chaining import fire_completion_triggers

    fire_completion_triggers.delay(run_id)


@celery_app.task(name=RUN_TASK_NAME)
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
    enqueue_completion_triggers(run_id)
