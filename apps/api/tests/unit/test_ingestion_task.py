"""Tests for the Celery task that ingests one document.

The task's body is composition — build the adapters, hand them to the pipeline — so what is
worth pinning is the wiring: the name the API will enqueue by, the application it is
registered on, the ceilings it runs under, and that the coroutine it wraps actually runs.
Everything about what the ingestion *does* belongs to ``ingest_document``, which is tested
against doubles in ``test_knowledge_ingestion.py``.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

import pytest

from enxame.config import Settings
from enxame.tasks.celery_app import HARD_TIME_LIMIT_MARGIN_SECONDS, _config, celery_app

INGEST_TASK_NAME = "enxame.ingest_document"


@pytest.fixture
def task_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import the task module with the environment its *task object* requires.

    Not the import itself — see the same fixture in ``test_runs_task.py``: the decorator
    returns a proxy, and what finalizes the application is the first attribute touched on it.
    """
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")

    from enxame.tasks import ingestion

    return ingestion


def settings() -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://u:p@db/enxame", redis_url="redis://redis:6379/0"
    )


def test_the_task_registers_under_the_name_the_api_will_enqueue(task_module: ModuleType) -> None:
    """Written as a literal on purpose.

    Compared against the module's own constant, this test would agree with any rename and
    prove only that the constant is used — while an upload enqueued a string no worker knows.
    """
    assert task_module.ingest_document_task.name == INGEST_TASK_NAME
    assert INGEST_TASK_NAME in celery_app.tasks


def test_the_task_belongs_to_this_projects_application(task_module: ModuleType) -> None:
    assert task_module.ingest_document_task.app is celery_app


def test_this_module_is_one_the_worker_is_told_to_import(task_module: ModuleType) -> None:
    """A worker registers only the tasks it imported.

    Leaving this module out of ``include`` gives a worker that comes up healthy and rejects
    every upload's task as unregistered — while the document sits in ``pending`` for ever,
    which is indistinguishable from a queue that is merely busy.
    """
    assert task_module.__name__ in _config(settings()).get("include", [])


def test_ingestion_runs_under_its_own_ceiling_rather_than_a_runs() -> None:
    """The queue is shared; the clock is not.

    A 20 MiB PDF embedded on CPU outlives ``RUN_SOFT_TIME_LIMIT``, and under a run's limit it
    would be killed halfway and recorded as a failure of the document rather than of the limit.
    """
    annotations = _config(settings())["task_annotations"][INGEST_TASK_NAME]

    assert annotations["soft_time_limit"] > settings().run_soft_time_limit
    assert annotations["soft_time_limit"] == settings().ingestion_soft_time_limit


def test_the_hard_limit_stays_above_the_soft_one(task_module: ModuleType) -> None:
    """The margin is the time the terminal write is given.

    A hard limit at or below the soft one fires first, every time: the process is killed
    before the pipeline can record why, and the document stays ``processing`` — which no
    redelivery will ever claim again.
    """
    annotations = _config(settings())["task_annotations"][INGEST_TASK_NAME]

    assert (
        annotations["time_limit"] == annotations["soft_time_limit"] + HARD_TIME_LIMIT_MARGIN_SECONDS
    )


def test_nothing_retries_an_ingestion_by_itself(task_module: ModuleType) -> None:
    """A retry here could only occupy a worker.

    The claim happens first and every failure after it is recorded on the document, so a
    redelivery finds a document in ``processing`` and is refused. Reprocessing is an operator
    action against a document they can see failed.
    """
    # ``getattr`` with a default because Celery only sets the attribute when a policy was
    # declared — its absence *is* the assertion, and reading it directly is an
    # ``AttributeError`` rather than a pass.
    assert getattr(task_module.ingest_document_task, "autoretry_for", ()) == ()


def test_the_task_runs_the_coroutine_it_wraps(
    task_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``asyncio.run`` is the whole body; forgetting to await it would be a silent no-op."""
    ingested: list[str] = []

    async def fake_ingest(document_id: str, **_: Any) -> None:
        ingested.append(document_id)

    monkeypatch.setattr(task_module, "ingest_document", fake_ingest)
    monkeypatch.setattr(task_module, "dispose_engine", _noop)
    monkeypatch.setattr(task_module, "get_session_factory", lambda: object())

    task_module.ingest_document_task("doc-1")

    assert ingested == ["doc-1"]


async def _noop() -> None:
    return None
