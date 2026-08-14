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
    """Replace the three things the task cannot do here — Redis, a session, and a publish.

    Returns the bus it will use, the list the executor records into, and the list the
    chaining publisher records into, so a test can read what the task did with each.
    """
    buses: list[FakeBus] = []
    executed: list[str] = []
    # One list for both publishes, so a test can assert the *order* between them as well as
    # that each happened. The order is load-bearing: whichever is published second is not
    # published at all if the first one raises.
    chained: list[str] = []

    class RecordingExecutor:
        def __init__(self, *, store: Any, bus: Any, runtime: Any, **_: Any) -> None:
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
    # The two seams that would otherwise reach a broker. Named at module level for exactly
    # this, the same way ``api.routes.agents.enqueue_run`` is — and *both* have to be
    # replaced: one left real reaches Redis, retries twenty times, and turns a unit suite into
    # a four-minute one that still passes.
    monkeypatch.setattr(
        module, "enqueue_completion_triggers", lambda run_id: chained.append("chain")
    )
    monkeypatch.setattr(module, "enqueue_memory_update", lambda run_id: chained.append("memory"))
    return buses, executed, chained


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


def test_the_task_retries_only_what_a_second_attempt_could_fix(
    task_module: ModuleType,
) -> None:
    """A retry is a second execution, and it is safe here for exactly one reason.

    ``RunExecutor`` turns every failure it observes into a terminal state, so a redelivery
    arriving after the executor ran finds a run that is no longer pending and is refused by
    ``claim``. What is left for a retry to cover is the failure *before* the executor runs —
    a worker starting while Postgres is still coming up — where the run is still pending and
    a second attempt is a legitimate first execution.

    ``ConnectionError``, the builtin the draft used, is deliberately absent: neither asyncpg
    nor redis-py raises it for a dropped socket, so that policy almost never fired.
    """
    assert task_module.execute_run.autoretry_for == task_module.RETRY_FOR
    assert ConnectionError not in task_module.RETRY_FOR


def test_retries_are_spread_out_rather_than_synchronised(task_module: ModuleType) -> None:
    """The failures being retried are a dependency restarting, and a worker pool retrying in
    lockstep is what turns a restart into an outage."""
    assert task_module.execute_run.retry_backoff is True
    assert task_module.execute_run.retry_jitter is True
    assert task_module.execute_run.max_retries == 3


def test_the_soft_time_limit_reaches_the_executor_as_an_injected_type(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Phase 1's handler for it lived here and was unreachable.

    ``SoftTimeLimitExceeded`` derives from ``Exception``, so the executor's broad handler
    caught it first and recorded the exception's type name — the error code the design names
    never appeared in a row. It is now passed *into* the executor, which keeps Celery out of
    ``services`` and puts the clause where its order can be controlled.
    """
    from celery.exceptions import SoftTimeLimitExceeded

    built: list[Any] = []

    class RecordingExecutor:
        def __init__(self, **kwargs: Any) -> None:
            built.append(kwargs)

        async def execute(self, run_id: str) -> None:
            return None

    @asynccontextmanager
    async def fake_session():
        yield object()

    monkeypatch.setattr(task_module, "RedisEventBus", lambda *a, **k: FakeBus())
    monkeypatch.setattr(task_module, "get_session_factory", lambda: fake_session)
    monkeypatch.setattr(task_module, "RunExecutor", RecordingExecutor)
    # Both publishes, or the one left real reaches a broker that is not there.
    monkeypatch.setattr(task_module, "enqueue_completion_triggers", lambda run_id: None)
    monkeypatch.setattr(task_module, "enqueue_memory_update", lambda run_id: None)

    task_module.execute_run("run-1")

    assert built[0]["soft_time_limit_exceptions"] == (SoftTimeLimitExceeded,)


def test_the_task_runs_the_coroutine_it_wraps(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Celery calls the task synchronously; a coroutine it merely built would never run.

    The worker would report every run as having succeeded in microseconds, and every run
    would stay ``pending`` for ever.
    """
    buses, executed, _ = wire(task_module, monkeypatch)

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
    buses, _, _ = wire(task_module, monkeypatch, error=RuntimeError("the database is gone"))

    with pytest.raises(RuntimeError, match="the database is gone"):
        task_module.execute_run("run-1")

    assert buses[0].closed is True


def test_a_finished_run_publishes_whatever_it_triggers(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Published from here and not from inside the executor (invariant I4).

    ``_run`` has returned, so the terminal state is written and its transaction is closed —
    the next agent reads a finished run rather than one still being written. Doing it in
    ``RunExecutor``'s ``finally`` would hang the guarantee that no run is left ``running`` on
    a broker call succeeding.
    """
    _, executed, chained = wire(task_module, monkeypatch)

    task_module.execute_run("run-1")

    assert executed == ["run-1"]
    # The chaining before the summariser, and the order is the assertion. A publish that
    # raises takes the task down, so whatever goes second does not go at all — and these are
    # not worth the same: chaining starts another agent's work, while the memory is a note
    # about work already finished.
    assert chained == ["chain", "memory"]


def test_a_run_whose_task_raised_does_not_chain(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The executor re-raises exactly the failures it could not record — a run it could not
    load, a cancellation. Neither is something the next agent should be started from."""
    _, _, chained = wire(task_module, monkeypatch, error=RuntimeError("the database is gone"))

    with pytest.raises(RuntimeError):
        task_module.execute_run("run-1")

    assert chained == []


def test_the_task_reaches_the_chaining_queue_through_one_replaceable_function() -> None:
    """The same discipline as ``api.routes.agents.enqueue_run``.

    The import lives inside the function, which is what keeps the module graph acyclic —
    ``tasks.chaining`` publishes ``execute_run`` — and what gives every test one seam to
    replace without importing Celery at all.
    """
    from enxame.tasks import runs

    assert callable(runs.enqueue_completion_triggers)
    assert "fire_completion_triggers" not in dir(runs)
