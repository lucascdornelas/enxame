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

# Imported by the worker at startup, which is the only thing that puts the run task in its
# registry. Not imported here: that module imports this one.
TASK_MODULES = ["enxame.tasks.runs"]


def _config(settings: Settings) -> dict[str, Any]:
    return {
        "include": TASK_MODULES,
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
    }


def build_celery_app(settings: Settings | None = None) -> Celery:
    """The configured application. ``settings`` defaults to the process environment's."""
    app = Celery("enxame")
    app.add_defaults(lambda: _config(settings or get_settings()))
    return app


celery_app = build_celery_app()
