"""Tests for the Celery task that runs one agent.

The task's body is composition — build the adapters, hand them to the executor — so what is
worth pinning is the wiring rather than the work: the name the API enqueues by, the
application the task is registered on, that nothing retries it by itself, that the
coroutine it wraps actually runs, and that a failed run does not leak the Redis connection
it opened. Everything about what the run *does* belongs to ``RunExecutor``, which is tested
against doubles, and everything about talking to a real broker belongs to the integration
suite the compose file brings.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import ModuleType
from typing import Any

import pytest

from enxame.tasks.celery_app import celery_app

RUN_TASK_NAME = "enxame.execute_run"


@pytest.fixture
def task_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import the task module, with the environment its *task object* requires.

    Not the import itself: ``@celery_app.task`` on an unfinalized application returns a
    ``PromiseProxy``, so the module imports on a bare machine and resolves nothing. What
    finalizes the application — reading ``Settings``, whose mandatory fields come from the
    process environment — is the first attribute touched on the task, and every test below
    touches one. The environment is set in a fixture rather than at module scope because
    that is where the precondition actually belongs.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    from enxame.tasks import runs

    return runs


class FakeBus:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def wire(module: ModuleType, monkeypatch: pytest.MonkeyPatch, error: Exception | None = None):
    """Replace the two things the task cannot build here — a Redis client and a session.

    Returns the bus it will use and the list the executor records into, so a test can read
    what the task did with them.
    """
    buses: list[FakeBus] = []
    executed: list[str] = []

    class RecordingExecutor:
        def __init__(self, *, store: Any, bus: Any, runtime: Any) -> None:
            self.bus = bus

        async def execute(self, run_id: str) -> None:
            executed.append(run_id)
            if error is not None:
                raise error

    @asynccontextmanager
    async def fake_session():
        yield object()

    def fake_bus(*args: Any, **kwargs: Any) -> FakeBus:
        bus = FakeBus()
        buses.append(bus)
        return bus

    monkeypatch.setattr(module, "RedisEventBus", fake_bus)
    monkeypatch.setattr(module, "get_session_factory", lambda: fake_session)
    monkeypatch.setattr(module, "RunExecutor", RecordingExecutor)
    return buses, executed


def test_the_task_registers_under_the_name_the_api_enqueues(task_module: ModuleType) -> None:
    """The API sends this string; a rename here is a run that is queued and never runs.

    Written as a literal on purpose. Compared against the module's own constant, the test
    would agree with any rename and prove only that the constant is used.
    """
    assert task_module.execute_run.name == RUN_TASK_NAME
    assert RUN_TASK_NAME in celery_app.tasks


def test_the_task_belongs_to_this_projects_application(task_module: ModuleType) -> None:
    """``celery -A enxame.tasks.celery_app`` runs the tasks of *that* app and no other."""
    assert task_module.execute_run.app is celery_app


def test_this_module_is_the_one_the_worker_is_told_to_import(task_module: ModuleType) -> None:
    """The other half of ``include``: the configuration names a module, and this is it.

    A worker registers only the tasks it imported. Renaming this module leaves the
    configuration pointing at nothing — an ``ImportError`` Celery swallows — and every run
    the API enqueues is then rejected as unregistered by a worker that came up healthy.
    """
    assert task_module.__name__ in celery_app.conf.include


def test_nothing_retries_the_task_by_itself(task_module: ModuleType) -> None:
    """A retry is a second execution, and a run is not idempotent work.

    The draft declared ``autoretry_for=(ConnectionError,)`` — the builtin, which is what a
    dropped socket to Postgres or Redis raises, mid-run, when the run is most likely to be
    half finished. What protects a redelivered task now is the executor's claim; a retry
    policy would be a second way in that the claim then has to refuse anyway, turning a
    transient blip into a run that is silently never completed instead of one that failed.
    """
    assert getattr(task_module.execute_run, "autoretry_for", ()) == ()


def test_the_task_runs_the_coroutine_it_wraps(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Celery calls the task synchronously; a coroutine it merely built would never run.

    The worker would report every run as having succeeded in microseconds, and every run
    would stay ``pending`` for ever.
    """
    buses, executed = wire(task_module, monkeypatch)

    task_module.execute_run("run-1")

    assert executed == ["run-1"]
    assert buses[0].closed is True


def test_a_failed_run_still_closes_the_bus_and_reports_the_failure(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bus owns a Redis client per task; leaked once per failure, they accumulate.

    The exception keeps travelling because the worker's log is the only place a failure
    the executor could not record — one raised by the store itself — is visible at all.
    """
    buses, _ = wire(task_module, monkeypatch, error=RuntimeError("the database is gone"))

    with pytest.raises(RuntimeError, match="the database is gone"):
        task_module.execute_run("run-1")

    assert buses[0].closed is True
