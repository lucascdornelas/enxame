"""The Celery application: how work crosses the process boundary, decided in one place.

Every value below is a choice with a consequence, and none of them is visible in a
traceback when it is wrong.

*JSON only, in both directions.* ``accept_content`` is what the worker is willing to
deserialize from the broker, and ``result_accept_content`` the same for the result backend.
Celery's historical default included pickle, and pickle deserialization is arbitrary code
execution — so anything that can write to the Redis this worker reads would own the worker.
Redis has no per-key authorization to fall back on. This is a security boundary, not a
preference, which is why the accepted list is stated explicitly on both sides rather than
left to the default that happens to be safe today.

*Two time limits, and the order between them is the point.* The soft limit raises
``SoftTimeLimitExceeded`` inside the task, where the run executor catches it and writes a
terminal state; the hard limit kills the process, and a killed process writes nothing —
leaving the run in ``running`` with nothing to recover it. The margin between them is the
time the terminal write is given. Derived from one setting so they cannot drift apart, and
added rather than subtracted: a hard limit below the soft one fires first, every time, and
the soft handler becomes unreachable.

*``task_acks_late`` with a prefetch of one.* A run is long and expensive, so a worker that
dies mid-run should not have its message quietly acknowledged — the task comes back. What
makes that safe is ``RunExecutor``'s claim: a redelivery of a run that already started is
refused rather than executed twice. The gain is real for the crash that happens *before*
the claim, where the run is still pending and the redelivery legitimately runs it. A
prefetch of one keeps a worker from reserving runs it will not start for minutes.

*The task module is named, not discovered.* The draft called
``autodiscover_tasks(["enxame.tasks"])``, which imports ``<package>.<related_name>`` for
each package listed — ``enxame.tasks.tasks``, a module that does not exist. The import
error is swallowed by design, so a worker started that way comes up with an empty registry
and rejects every run as an unregistered task, while everything about the worker's own
startup looks healthy. ``include`` names the module instead, and the name is asserted
against the module that actually defines the task.

``_config`` is a plain function of ``Settings`` so the choices above can be read back in a
test against known settings, and ``add_defaults`` takes a callable so that importing this
module does not read the process environment — matching the rest of the codebase, where
nothing resolves settings until something is built. The worker CLI
(``celery -A enxame.tasks.celery_app``) still finds ``celery_app`` where it expects it, and
resolves the configuration when it starts.
"""

from __future__ import annotations

from typing import Any

from celery import Celery

from enxame.config import Settings, get_settings

# The soft limit belongs to the agent's work; this is the grace after it for the executor
# to record why the run ended, before the process is killed outright.
HARD_TIME_LIMIT_MARGIN_SECONDS = 60

# Imported by the worker at startup, which is the only thing that puts the tasks in its
# registry. Not imported here: those modules import this one.
TASK_MODULES = [
    "enxame.tasks.runs",
    "enxame.tasks.beat",
    "enxame.tasks.chaining",
    "enxame.tasks.ingestion",
    "enxame.tasks.memory",
    "enxame.tasks.channels",
]

# The ingestion task, named by string for the reason the beat's entry names ``tick`` by string:
# that module imports this one, and importing it back would be a cycle. A test in
# ``tests/unit/test_ingestion_task.py`` pins the two spellings together.
INGEST_TASK_NAME = "enxame.ingest_document"

# The turn a webhook delivery hands to a worker, named by string for the same reason — and
# for one more: the ingress publishes it, and the ingress must not import the task module.
# Loading the agent runtime into the web process would put a webhook's 5-second SLA behind
# LangGraph's import time.
PROCESS_CHANNEL_MESSAGE_TASK = "enxame.process_channel_message"

# How often the beat publishes ``tick``. The tick's own work is bounded by what is due, so
# this is the resolution of every schedule in the system: a cron expression naming a minute
# fires within a minute of it, and nothing finer than that is expressible.
TICK_INTERVAL_SECONDS = 60


def _beat_schedule() -> dict[str, Any]:
    """The beat's entire schedule: one entry, for ever.

    Celery Beat reads a *static* schedule from configuration, and this platform's schedules
    are rows an operator creates at runtime through a form — so the beat cannot know about
    them (D7, §3.6). It publishes ``tick``, and ``tick`` reads the table. A second entry here
    would be a schedule that only exists after a deploy, which is the thing this design
    exists to avoid.

    The task is named by string rather than imported: this module is imported *by*
    ``tasks.beat``, and importing it back would be a cycle.
    """
    return {
        "tick": {
            "task": "enxame.tick",
            "schedule": float(TICK_INTERVAL_SECONDS),
            # Dropped rather than queued if the beat was down and several are owed. They all
            # do the same thing — look at what is due now — so a backlog of ticks is a
            # backlog of identical work, and the schedules they would have fired are caught
            # up by the first one that runs.
            "options": {"expires": float(TICK_INTERVAL_SECONDS)},
        }
    }


def _config(settings: Settings) -> dict[str, Any]:
    return {
        "include": TASK_MODULES,
        "beat_schedule": _beat_schedule(),
        "broker_url": settings.redis_url,
        "result_backend": settings.redis_url,
        "task_serializer": "json",
        "result_serializer": "json",
        "accept_content": ["json"],
        "result_accept_content": ["json"],
        "timezone": "UTC",
        "enable_utc": True,
        "task_soft_time_limit": settings.run_soft_time_limit,
        "task_time_limit": settings.run_soft_time_limit + HARD_TIME_LIMIT_MARGIN_SECONDS,
        "task_acks_late": True,
        "worker_prefetch_multiplier": 1,
        # Ingestion's own ceilings, overriding the two above for that task alone.
        #
        # It shares this queue with ``execute_run`` — separate queues are configuration that
        # only pays for itself with volume — but it does not share the run's clock: a 20 MiB
        # PDF embedded on CPU is minutes of work, and under a run's limit it would be killed
        # halfway and recorded as a failure of the document rather than of the limit.
        #
        # Declared here rather than as decorator arguments because the arguments would be
        # evaluated at *import* time, and this codebase resolves settings only when something
        # is built — a task module that read ``Settings`` on import would stop being importable
        # on a machine with no database URL, which is every test machine.
        "task_annotations": {
            INGEST_TASK_NAME: {
                "soft_time_limit": settings.ingestion_soft_time_limit,
                "time_limit": settings.ingestion_soft_time_limit + HARD_TIME_LIMIT_MARGIN_SECONDS,
            }
        },
    }


def build_celery_app(settings: Settings | None = None) -> Celery:
    """The configured application. ``settings`` defaults to the process environment's."""
    app = Celery("enxame")
    app.add_defaults(lambda: _config(settings or get_settings()))
    return app


celery_app = build_celery_app()
