"""The schedule arithmetic, with the clock as an argument.

Every test here hands the functions a fixed ``now``. That is not tidiness: the three cases
the design names (§3.6) — a zone that is not UTC, an outage long enough to pass several
occurrences, and the two daylight-saving transitions — cannot be reached from the real clock
at all, and a scheduler whose correctness is only observable in October is a scheduler nobody
has checked.

The dates below are real transitions, not invented ones. New York moves forward on
2026-03-08 (02:00 → 03:00, so 02:30 never happens) and back on 2026-11-01 (02:00 → 01:00, so
01:30 happens twice). São Paulo has had no daylight saving since 2019 and is here as the
ordinary non-UTC case.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from enxame.services.trigger_scheduler import (
    ScheduleError,
    advance_schedule,
    next_occurrence,
    preview_occurrences,
)

NEW_YORK = "America/New_York"
SAO_PAULO = "America/Sao_Paulo"


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)  # type: ignore[arg-type]


def local(when: datetime, zone: str) -> str:
    return when.astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")


def test_the_expression_is_read_in_the_triggers_own_timezone():
    # 08:00 in São Paulo is 11:00 UTC. A scheduler that evaluated the expression in UTC would
    # fire this at 05:00 local, and would be wrong by exactly the offset all year.
    when = next_occurrence("0 8 * * *", SAO_PAULO, utc(2026, 8, 13, 0, 0))
    assert when == utc(2026, 8, 13, 11, 0)
    assert local(when, SAO_PAULO) == "2026-08-13 08:00"


def test_the_answer_is_strictly_after_the_instant_given():
    # Otherwise a trigger that has just fired computes the same instant as its next one and
    # fires for ever in a tight loop.
    assert next_occurrence("0 8 * * *", SAO_PAULO, utc(2026, 8, 13, 11, 0)) == utc(
        2026, 8, 14, 11, 0
    )


def test_a_wall_clock_time_that_the_spring_transition_deletes_does_not_fire():
    # On 2026-03-08 New York goes 01:59 → 03:00, so 02:30 does not exist. croniter answers
    # 03:00 for it — a time the operator did not schedule — and the requirement is that the
    # occurrence is skipped, not moved.
    when = next_occurrence("30 2 * * *", NEW_YORK, utc(2026, 3, 7, 12, 0))
    assert local(when, NEW_YORK) == "2026-03-09 02:30"


def test_an_hour_the_spring_transition_keeps_still_fires():
    # The complement of the test above, and the reason the check is "does this instant
    # satisfy the expression" rather than "is this a transition day".
    when = next_occurrence("0 3 * * *", NEW_YORK, utc(2026, 3, 7, 12, 0))
    assert local(when, NEW_YORK) == "2026-03-08 03:00"


def test_a_wall_clock_time_the_autumn_transition_repeats_fires_once():
    # On 2026-11-01 New York goes 01:59 EDT → 01:00 EST, so 01:30 happens twice — once at
    # 05:30 UTC and once at 06:30 UTC. The first is the occurrence; the second is the same
    # scheduled time coming round again and must not produce a second run.
    first = next_occurrence("30 1 * * *", NEW_YORK, utc(2026, 10, 31, 12, 0))
    assert first == utc(2026, 11, 1, 5, 30)

    following = next_occurrence("30 1 * * *", NEW_YORK, first)
    assert following == utc(2026, 11, 2, 6, 30)
    assert local(following, NEW_YORK) == "2026-11-02 01:30"


def test_an_outage_fires_once_rather_than_once_per_missed_occurrence():
    # Three hours down, an hourly schedule. The run that matters is the one happening now;
    # replaying the three that were missed is three agents doing yesterday's work at once,
    # and paying for it.
    advance = advance_schedule(
        scheduled_for=utc(2026, 8, 13, 9, 0),
        expression="0 * * * *",
        timezone=SAO_PAULO,
        now=utc(2026, 8, 13, 12, 30),
    )
    assert advance.next_run_at == utc(2026, 8, 13, 13, 0)
    # Reported rather than silent: an operator who lost three hours of a schedule should be
    # able to find that out from the log rather than from the gap in the run list.
    assert advance.skipped == 3


def test_a_schedule_that_is_merely_due_skips_nothing():
    advance = advance_schedule(
        scheduled_for=utc(2026, 8, 13, 11, 0),
        expression="0 8 * * *",
        timezone=SAO_PAULO,
        now=utc(2026, 8, 13, 11, 0, 3),
    )
    assert advance.next_run_at == utc(2026, 8, 14, 11, 0)
    assert advance.skipped == 0


def test_the_next_time_is_computed_from_the_scheduled_time_and_not_from_now():
    # The difference between 08:00 staying 08:00 and sliding a few seconds a day until it is
    # 08:04 by December. ``now`` is deliberately past the scheduled instant here, which is
    # always true — the tick runs after the moment it is reacting to.
    advance = advance_schedule(
        scheduled_for=utc(2026, 8, 13, 11, 0),
        expression="0 8 * * *",
        timezone=SAO_PAULO,
        now=utc(2026, 8, 13, 11, 0, 47),
    )
    assert local(advance.next_run_at, SAO_PAULO) == "2026-08-14 08:00"


def test_an_outage_longer_than_the_catch_up_bound_still_lands_in_the_future():
    # A minutely schedule and a year down is over half a million occurrences to step
    # through. The loop gives up and computes from ``now`` instead; what may not happen is
    # an answer in the past, which would make the trigger due again immediately and spin.
    advance = advance_schedule(
        scheduled_for=utc(2025, 8, 13, 0, 0),
        expression="* * * * *",
        timezone=SAO_PAULO,
        now=utc(2026, 8, 13, 12, 0),
    )
    assert advance.next_run_at > utc(2026, 8, 13, 12, 0)
    assert advance.next_run_at <= utc(2026, 8, 13, 12, 1)


def test_a_naive_instant_is_refused_rather_than_assumed_to_be_utc():
    # Every timestamp in this system is stored with a zone. One that arrives without is a
    # bug in the caller, and guessing UTC would turn it into a schedule quietly off by the
    # offset.
    naive = datetime(2026, 8, 13, 0, 0)  # noqa: DTZ001 - the absent zone is the subject here
    with pytest.raises(ScheduleError):
        next_occurrence("0 8 * * *", SAO_PAULO, naive)


def test_an_invalid_expression_is_refused():
    with pytest.raises(ScheduleError):
        next_occurrence("not a cron expression", SAO_PAULO, utc(2026, 8, 13, 0, 0))


def test_an_unknown_timezone_is_refused():
    with pytest.raises(ScheduleError):
        next_occurrence("0 8 * * *", "Mars/Olympus_Mons", utc(2026, 8, 13, 0, 0))


def test_preview_answers_the_next_occurrences_in_order():
    # What the registration form shows. A cron expression is written wrong quietly and often,
    # and five real timestamps is the only thing that turns that into a visible mistake
    # before the first fire.
    occurrences = preview_occurrences("0 8 * * 1-5", SAO_PAULO, utc(2026, 8, 13, 12, 0), count=5)
    assert [local(when, SAO_PAULO) for when in occurrences] == [
        "2026-08-14 08:00",
        "2026-08-17 08:00",
        "2026-08-18 08:00",
        "2026-08-19 08:00",
        "2026-08-20 08:00",
    ]
