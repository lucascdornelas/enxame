"""The task that follows an agent's completion into the next agent.

A task of its own rather than a step at the end of ``execute_run``, and that separation is
the invariant (I4) rather than a preference. ``RunExecutor``'s ``finally`` exists to promise
that no run is left ``running``; a trigger query and N enqueues hung off it would make that
promise depend on chaining, on the trigger table being readable, and on the broker being up.

So the ordering is: the run reaches a terminal state and its transaction commits, *then* this
is published. What that costs is a window — a worker killed between the two loses the link —
and what it buys is that a chain failing can never leave a run in an unrecoverable state. The
lost link is recoverable by hand; a run stuck in ``running`` was not, until the tick's sweep.

``dispose_engine`` in the ``finally`` for the reason ``tasks.runs`` and ``tasks.beat`` both
have one: ``asyncio.run`` builds a loop per task while ``db.base`` caches the engine, so the
pool outlives the loop its connections were opened on.
"""

from __future__ import annotations

import asyncio
import uuid

import structlog

from enxame.config import get_settings
from enxame.db.base import dispose_engine, get_session_factory
from enxame.services.chaining import fire_completion_triggers as follow_links
from enxame.tasks.celery_app import celery_app

logger = structlog.get_logger(__name__)

CHAIN_TASK_NAME = "enxame.fire_completion_triggers"


async def _publish(run_id: str) -> None:
    """Hand a chained run to the worker queue.

    The import is inside the function for the reason ``api.routes.agents.enqueue_run`` gives:
    ``enxame.tasks.runs`` is the worker's composition root and pulls in LangGraph, the Redis
    bus and the HTTP tool executor.
    """
    from enxame.tasks.runs import execute_run

    # Named after the run, like every other publish of this task. ``POST /runs/{id}/cancel``
    # revokes by task id and derives it from the run's, so a publish that let Celery generate
    # one would leave a run nobody could stop — moved to ``cancelled`` in the row while its
    # worker carried on.
    execute_run.apply_async(args=[run_id], task_id=run_id)


async def _fire(run_id: str) -> None:
    settings = get_settings()
    try:
        async with get_session_factory()() as session:
            await follow_links(
                session,
                uuid.UUID(run_id),
                publish=_publish,
                max_chain_depth=settings.max_chain_depth,
            )
    finally:
        await dispose_engine()


@celery_app.task(name=CHAIN_TASK_NAME)
def fire_completion_triggers(run_id: str) -> None:
    """Start whatever this finished run triggers. Safe to deliver twice.

    A redelivery creates no second link: every link is inserted with the source run's id as
    its idempotency key, and the unique index on ``(trigger_id, idempotency_key)`` refuses
    the duplicate. That is what makes ``task_acks_late`` safe here as well as for runs.
    """
    asyncio.run(_fire(run_id))
