"""Tests for the Celery task that summarises a finished run.

The body is composition and one decision: what a conflict does. Everything about *what* is
summarised belongs to ``services.memory``, which is driven against doubles.

The wiring assertions matter more here than usual, because nothing waits on this task. A
summariser that is never published, or published under a name no worker knows, produces an
agent that simply never learns anything — and every run it does is a success.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

import pytest

from enxame.services.memory import MemoryOutcome
from enxame.tasks.celery_app import _config, celery_app

MEMORY_TASK_NAME = "enxame.update_agent_memory"


@pytest.fixture
def task_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import the task module with the environment its *task object* requires."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    from enxame.tasks import memory

    return memory


def settings():
    from enxame.config import Settings

    return Settings(
        database_url="postgresql+asyncpg://u:p@db/enxame", redis_url="redis://redis:6379/0"
    )


def wire(module: ModuleType, monkeypatch: pytest.MonkeyPatch, outcome: MemoryOutcome) -> list[str]:
    """Replace the two things this cannot do here: a database and a provider."""
    seen: list[str] = []

    async def fake_update(run_id: str, **_: Any) -> MemoryOutcome:
        seen.append(run_id)
        return outcome

    async def noop() -> None:
        return None

    monkeypatch.setattr(module, "update_agent_memory", fake_update)
    monkeypatch.setattr(module, "dispose_engine", noop)
    monkeypatch.setattr(module, "get_session_factory", lambda: object())
    monkeypatch.setattr(module, "DbMemoryStore", lambda factory: object())
    monkeypatch.setattr(module, "ChatMemoryBuilder", lambda: object())
    return seen


def test_the_task_registers_under_the_name_the_run_enqueues(task_module: ModuleType) -> None:
    """A literal on purpose: compared against the module's constant this would agree with
    any rename, while every finished run published a string no worker knows."""
    assert task_module.update_memory.name == MEMORY_TASK_NAME
    assert MEMORY_TASK_NAME in celery_app.tasks


def test_this_module_is_one_the_worker_is_told_to_import(task_module: ModuleType) -> None:
    """Left out of ``include``, a worker comes up healthy and rejects every summarisation —
    and an agent that never learns anything looks exactly like one with nothing to learn."""
    assert task_module.__name__ in _config(settings()).get("include", [])


def test_a_written_summary_completes_the_task(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = wire(task_module, monkeypatch, MemoryOutcome.WRITTEN)

    task_module.update_memory("run-1")

    assert seen == ["run-1"]


def test_a_run_with_nothing_to_learn_from_is_not_an_error(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Most runs of a memory-disabled agent land here, and a failing task per run would fill
    the log with a failure that is the configured behaviour."""
    wire(task_module, monkeypatch, MemoryOutcome.SKIPPED)

    task_module.update_memory("run-1")


def test_a_conflict_is_raised_so_the_retry_policy_decides(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one failure a retry reliably fixes: the second attempt reads the summary that won.

    Returned quietly instead, the run this task was fired for would never be represented in
    the agent's memory at all — and nothing would say so.
    """
    wire(task_module, monkeypatch, MemoryOutcome.CONFLICT)

    with pytest.raises(task_module.MemoryConflict):
        task_module.update_memory("run-1")


def test_two_attempts_and_no_more(task_module: ModuleType) -> None:
    """§5.3. Retrying for ever would keep a provider outage alive in the queue long after the
    runs it was summarising stopped mattering."""
    assert task_module.update_memory.max_retries == 1
    # By subclass rather than by identity: the policy is declared broadly on purpose, and
    # what has to hold is that a conflict is covered by it — not how it is spelled.
    declared = tuple(getattr(task_module.update_memory, "autoretry_for", ()))
    assert issubclass(task_module.MemoryConflict, declared)


def test_the_run_task_publishes_the_summariser_after_the_run_is_committed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """I4, at the seam. Published from the task rather than the executor, so the summariser
    reads a finished row — and cannot reopen a run that is already over."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    from enxame.tasks import runs

    published: list[str] = []
    monkeypatch.setattr(runs, "enqueue_memory_update", published.append)
    monkeypatch.setattr(runs, "enqueue_completion_triggers", lambda run_id: None)
    monkeypatch.setattr(runs.asyncio, "run", lambda coroutine: coroutine.close())

    runs.execute_run("run-1")

    assert published == ["run-1"]
