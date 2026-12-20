"""Tests for the Celery configuration, which is a set of decisions rather than behaviour.

None of this needs a broker to be true, and none of it announces itself when it is wrong: a
hard time limit below the soft one looks like configuration right up to the moment a run
takes too long and is killed before it can record why; an ``accept_content`` that admits
pickle looks like configuration until someone with write access to Redis executes code in
the worker.

``_config`` is a function of ``Settings``, so every assertion below is against settings this
module chose rather than against whatever the developer's environment happens to hold.
"""

from __future__ import annotations

import pytest

from enxame.config import Settings
from enxame.tasks.beat import TICK_TASK_NAME
from enxame.tasks.celery_app import (
    HARD_TIME_LIMIT_MARGIN_SECONDS,
    TICK_INTERVAL_SECONDS,
    _config,
    build_celery_app,
)

REDIS_URL = "redis://redis:6379/0"


class SettingsRead(Exception):
    """Raised by a stand-in for ``get_settings`` to record that it was called."""


def make_settings(**overrides: object) -> Settings:
    fields: dict[str, object] = {
        "anthropic_api_key": "sk-test",
        "database_url": "postgresql+asyncpg://u:p@db/enxame",
        "redis_url": REDIS_URL,
    }
    fields.update(overrides)
    return Settings(_env_file=None, **fields)  # type: ignore[arg-type]


def test_the_hard_time_limit_is_above_the_soft_one() -> None:
    """The order between them is the whole reason there are two.

    The soft limit raises inside the task, where the executor catches it and writes a
    terminal state. The hard limit kills the process, and a killed process records
    nothing — leaving the run in ``running`` with no sweep to recover it. Derived from one
    setting with a sign error, the hard limit fires first every time and the soft handler
    becomes code that can never run.
    """
    config = _config(make_settings(run_soft_time_limit=600))

    assert config["task_time_limit"] > config["task_soft_time_limit"]


def test_both_time_limits_come_from_the_one_setting() -> None:
    """So they cannot drift apart, and the gap is always the margin the write is given."""
    config = _config(make_settings(run_soft_time_limit=42))

    assert config["task_soft_time_limit"] == 42
    assert config["task_time_limit"] == 42 + HARD_TIME_LIMIT_MARGIN_SECONDS


def test_the_margin_is_long_enough_to_record_a_terminal_state() -> None:
    """A second or two of grace would be a hard limit with extra steps."""
    assert HARD_TIME_LIMIT_MARGIN_SECONDS >= 30


@pytest.mark.parametrize("key", ["accept_content", "result_accept_content"])
def test_the_worker_deserializes_json_and_nothing_else(key: str) -> None:
    """A security boundary, not a preference.

    ``accept_content`` is what the worker will deserialize off the broker, and
    ``result_accept_content`` the same for the result backend. Pickle deserialization is
    arbitrary code execution, and Redis has no per-key authorization behind it — so
    anything able to write to this Redis would own the worker. Both lists are stated
    explicitly rather than left to a default that is safe only today.
    """
    config = _config(make_settings())

    assert config[key] == ["json"]
    assert "pickle" not in config[key]


@pytest.mark.parametrize("key", ["task_serializer", "result_serializer"])
def test_what_this_process_writes_is_json_too(key: str) -> None:
    assert _config(make_settings())[key] == "json"


def test_the_broker_and_the_result_backend_are_the_configured_redis() -> None:
    config = _config(make_settings())

    assert config["broker_url"] == REDIS_URL
    assert config["result_backend"] == REDIS_URL


def test_the_worker_is_told_which_module_defines_its_tasks() -> None:
    """A worker only knows the tasks it imported, and it imports what this names.

    The draft used ``autodiscover_tasks(["enxame.tasks"])``, which imports
    ``<package>.<related_name>`` — ``enxame.tasks.tasks``, which does not exist. The
    resulting ``ImportError`` is swallowed by design, so the worker starts clean, reports
    itself ready, and then rejects every run as an unregistered task. Verified against a
    fresh app: with ``include`` the registry holds ``enxame.execute_run`` after
    ``import_default_modules``; with autodiscovery it holds nothing.
    """
    assert _config(make_settings())["include"] == [
        "enxame.tasks.runs",
        "enxame.tasks.beat",
        "enxame.tasks.chaining",
        "enxame.tasks.ingestion",
        "enxame.tasks.memory",
        "enxame.tasks.channels",
    ]


def test_the_beat_publishes_the_tick_and_nothing_else() -> None:
    """Celery Beat reads a static schedule; this platform's schedules are rows.

    One entry, for ever (D7, §3.6). A second one here would be a schedule that only exists
    after a deploy, which is precisely what ``tick`` reading the table exists to avoid.
    """
    schedule = _config(make_settings())["beat_schedule"]

    assert list(schedule) == ["tick"]
    assert schedule["tick"]["task"] == TICK_TASK_NAME
    assert schedule["tick"]["schedule"] == float(TICK_INTERVAL_SECONDS)


def test_a_backlog_of_ticks_is_dropped_rather_than_run() -> None:
    """Every tick does the same thing — look at what is due *now*.

    So a beat that was down for an hour must not publish sixty of them: the first one to run
    catches up every schedule the others would have fired, and the other fifty-nine are
    fifty-nine sweeps of the runs table for nothing.
    """
    schedule = _config(make_settings())["beat_schedule"]

    assert schedule["tick"]["options"]["expires"] == float(TICK_INTERVAL_SECONDS)


def test_a_run_is_acknowledged_only_after_the_worker_is_through_it() -> None:
    """A worker killed mid-run gets its task back rather than losing it.

    Safe only because ``RunExecutor`` claims a run before executing it: the redelivery of
    a run that already started is refused, and the redelivery of one that never started is
    what this setting is for.
    """
    config = _config(make_settings())

    assert config["task_acks_late"] is True
    assert config["worker_prefetch_multiplier"] == 1


def test_the_application_reads_back_what_the_configuration_chose() -> None:
    """``add_defaults`` is a lazier way to configure an app than ``conf.update``, and
    laziness that lost the values would be discovered by a worker rather than here."""
    app = build_celery_app(make_settings(run_soft_time_limit=120))

    assert app.conf.task_time_limit == 120 + HARD_TIME_LIMIT_MARGIN_SECONDS
    assert app.conf.accept_content == ["json"]
    assert app.conf.broker_url == REDIS_URL
    assert app.backend.as_uri().startswith("redis://")


def test_building_the_application_does_not_read_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Importing this module must not require a configured process.

    Nothing else in this codebase resolves settings at import time — every adapter reads
    them when it is constructed — and the module-level ``celery_app`` the worker CLI needs
    would be the first exception, making an import of anything downstream of it fail on a
    machine without an ``ANTHROPIC_API_KEY``. The configuration is a callable Celery
    evaluates on first use, and this is the test that keeps it one.
    """

    def explode() -> Settings:
        raise SettingsRead

    monkeypatch.setattr("enxame.tasks.celery_app.get_settings", explode)

    app = build_celery_app()

    with pytest.raises(SettingsRead):
        _ = app.conf.broker_url
