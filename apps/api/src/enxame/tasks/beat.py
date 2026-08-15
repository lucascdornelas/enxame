"""The one periodic task, and the composition root of the beat's work.

**Why the schedule has a single entry.** Celery Beat reads a static schedule from
configuration, and this platform's schedules are rows an operator creates at runtime through
a form. The beat therefore cannot know about them at all (D7, §3.6): it publishes ``tick``
every sixty seconds, and ``tick`` is what reads the table. Adding a second entry here would
mean a schedule that only exists after a deploy.

**Two responsibilities, one cadence.** Firing due schedules and sweeping runs whose worker
died share a minute and a session, and separating them would duplicate the beat entry, the
session set-up and the disposal below for no gain.

**``dispose_engine`` in the ``finally``, for the same reason ``tasks.runs`` has one.**
``asyncio.run`` builds a fresh event loop per task while ``db.base`` caches the engine in a
module global, so the pool outlives the loop its connections were opened on and the *second*
tick borrows a connection whose transport belongs to a closed loop. It surfaces as
``RuntimeError: got Future attached to a different loop``, from inside asyncio, naming
nothing that would lead a reader to a database pool. Once a minute for the life of the
deployment, this is not a corner case.

**Publishing is direct here.** ``delay`` is a blocking publish that sleeps between retries,
which is why the HTTP routes hand it to a worker thread — but this task is synchronous and
owns its loop, so there is nothing to keep responsive and the wrapper would only add a
thread hop.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import structlog

from enxame.config import get_settings
from enxame.db.base import dispose_engine, get_session_factory
from enxame.services.trigger_scheduler import (
    run_due_schedules,
    sweep_orphan_runs,
    sweep_stuck_documents,
)
from enxame.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)

TICK_TASK_NAME = "enxame.tick"


async def _publish(run_id: str) -> None:
    """Hand a run to the worker queue.

    The import is inside the function, matching ``api.routes.agents.enqueue_run`` and for the
    same reason: ``enxame.tasks.runs`` is the *worker's* composition root, and importing it
    at module level would build LangGraph, the Redis bus and the HTTP tool executor inside
    the beat process, which never executes a graph.
    """
    from enxame.tasks.runs import execute_run

    # Named after the run, like every other publish of this task. ``POST /runs/{id}/cancel``
    # revokes by task id and derives it from the run's, so a publish that let Celery generate
    # one would leave a run nobody could stop — moved to ``cancelled`` in the row while its
    # worker carried on.
    execute_run.apply_async(args=[run_id], task_id=run_id)


async def _tick() -> None:
    settings = get_settings()
    now = datetime.now(UTC)
    try:
        async with get_session_factory()() as session:
            fired = await run_due_schedules(session, publish=_publish, now=now)
            swept = await sweep_orphan_runs(
                session, now=now, soft_time_limit=settings.run_soft_time_limit
            )
            # The document half, on the ingestion's own limit rather than the run's: an
            # ingestion runs under thirty minutes against a run's ten, and passing the run's
            # would sweep a large PDF that is embedding exactly as designed.
            documents = await sweep_stuck_documents(
                session, now=now, soft_time_limit=settings.ingestion_soft_time_limit
            )
        if fired or swept or documents:
            # Silent on an idle tick. This runs 1,440 times a day and a line per tick would
            # bury the ones that say something.
            logger.info("tick.done", fired=fired, swept=swept, documents=documents)
    finally:
        await dispose_engine()


@celery_app.task(name=TICK_TASK_NAME)
def tick() -> None:
    """Fire due schedules and recover runs whose worker is gone. Published by the beat."""
    asyncio.run(_tick())
