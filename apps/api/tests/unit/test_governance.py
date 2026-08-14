"""The monthly cost ceiling, as arithmetic with no database under it.

§5.5 gives two thresholds and one rule about resuming, and all three are decisions about
numbers: 80% warns, 100% pauses, and a resume must not be undone by the next run. Keeping
them in a pure function is what lets the awkward cases — the boundary, the second warning,
the month rolling over — be asserted without a run, a worker or a clock.

The service that calls this reads the spend and writes the outcome; what *is* the outcome
lives here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from enxame.domain.governance import CapVerdict, evaluate_cap, month_window


def cents(value: str) -> Decimal:
    return Decimal(value)


class TestNoCeiling:
    def test_an_agent_without_a_cap_is_never_stopped(self) -> None:
        """A null cap is the default and means "no ceiling", not "a ceiling of zero"."""
        assert evaluate_cap(spent=cents("9999"), cap=None, month="2026-08") is CapVerdict.OK


class TestTheThresholds:
    def test_below_four_fifths_is_nothing_to_say(self) -> None:
        assert evaluate_cap(spent=cents("79"), cap=cents("100"), month="2026-08") is CapVerdict.OK

    def test_exactly_four_fifths_warns(self) -> None:
        """§5.5 says 80%, so 80% warns. The boundary is pinned because "approaching" is the
        kind of word that turns into `>` in one commit and `>=` in the next."""
        assert evaluate_cap(spent=cents("80"), cap=cents("100"), month="2026-08") is CapVerdict.WARN

    def test_just_under_the_cap_still_only_warns(self) -> None:
        assert (
            evaluate_cap(spent=cents("99.9999"), cap=cents("100"), month="2026-08")
            is CapVerdict.WARN
        )

    def test_exactly_the_cap_pauses(self) -> None:
        """The ceiling is reached, not merely approached. `>=` because a run that lands
        exactly on the number has spent the whole budget."""
        assert (
            evaluate_cap(spent=cents("100"), cap=cents("100"), month="2026-08") is CapVerdict.PAUSE
        )

    def test_over_the_cap_pauses(self) -> None:
        # The ordinary case, because the ceiling is evaluated once per run: a single run can
        # carry the total past the line rather than up to it.
        assert (
            evaluate_cap(spent=cents("140"), cap=cents("100"), month="2026-08") is CapVerdict.PAUSE
        )


class TestWarningOnlyOnce:
    def test_a_month_already_warned_about_says_nothing_more(self) -> None:
        """The warning is a log line and a mark, not a state. Without this every run between
        80% and 100% would warn again — which is the range an agent spends most of a busy
        month in, and a warning that repeats forty times is one nobody reads."""
        assert (
            evaluate_cap(
                spent=cents("85"), cap=cents("100"), month="2026-08", warned_month="2026-08"
            )
            is CapVerdict.OK
        )

    def test_a_mark_from_last_month_does_not_suppress_this_month(self) -> None:
        assert (
            evaluate_cap(
                spent=cents("85"), cap=cents("100"), month="2026-08", warned_month="2026-07"
            )
            is CapVerdict.WARN
        )

    def test_having_warned_does_not_stop_the_pause(self) -> None:
        """The two are different events. A month that has been warned about is exactly the
        month most likely to reach the ceiling."""
        assert (
            evaluate_cap(
                spent=cents("120"), cap=cents("100"), month="2026-08", warned_month="2026-08"
            )
            is CapVerdict.PAUSE
        )


class TestResuming:
    def test_an_override_for_this_month_stops_the_repause(self) -> None:
        """Without this the resume button is decorative.

        The spend is over the cap and stays over — the month's runs already happened. So the
        next run ends, the service sums the month, finds the same excess and pauses the agent
        again, and the operator's decision lasts exactly one run. The override records that
        somebody looked at the number and said continue.
        """
        assert (
            evaluate_cap(
                spent=cents("140"), cap=cents("100"), month="2026-08", override_month="2026-08"
            )
            is CapVerdict.OK
        )

    def test_an_override_expires_when_the_month_does(self) -> None:
        """It is a decision about *this* month's spend. Carrying it forward would be an agent
        whose ceiling somebody switched off a year ago and nobody remembers."""
        assert (
            evaluate_cap(
                spent=cents("140"), cap=cents("100"), month="2026-09", override_month="2026-08"
            )
            is CapVerdict.PAUSE
        )

    def test_an_override_also_silences_the_warning(self) -> None:
        # Warning an operator who has already seen the number and decided to continue is
        # noise about a decision they made.
        assert (
            evaluate_cap(
                spent=cents("85"), cap=cents("100"), month="2026-08", override_month="2026-08"
            )
            is CapVerdict.OK
        )


class TestDegenerateCeilings:
    def test_a_cap_of_zero_pauses_at_the_first_cent(self) -> None:
        """Zero is a legitimate ceiling — "this agent must not spend" — and it has to mean
        that rather than dividing by nothing."""
        assert (
            evaluate_cap(spent=cents("0.0001"), cap=cents("0"), month="2026-08") is CapVerdict.PAUSE
        )

    def test_a_cap_of_zero_with_nothing_spent_is_already_at_the_ceiling(self) -> None:
        # `spent >= cap` with both at zero. Pausing an agent that has not run yet is the
        # correct reading of a ceiling of zero, and the only alternative is special-casing it.
        assert evaluate_cap(spent=cents("0"), cap=cents("0"), month="2026-08") is CapVerdict.PAUSE

    def test_a_negative_cap_is_treated_as_zero_rather_than_ignored(self) -> None:
        """Nothing should write one — the column is checked at the API — but a ceiling that
        failed open on a value nobody expected would be a ceiling with a hole in it."""
        assert evaluate_cap(spent=cents("0"), cap=cents("-5"), month="2026-08") is CapVerdict.PAUSE


@pytest.mark.parametrize("spent", ["0", "1", "79.99"])
def test_the_ordinary_case_is_silence(spent: str) -> None:
    """Most runs of most agents. Asserted as a group because the cost of this function being
    chatty is a log nobody reads and a pause nobody expected."""
    assert evaluate_cap(spent=cents(spent), cap=cents("100"), month="2026-08") is CapVerdict.OK


class TestTheMonthWindow:
    """The half-open interval a month's spend is summed over, and the label it is stored as.

    Pure because the awkward cases are arithmetic: December rolls into the next January, and
    the end of the window is the *start* of the following month rather than the last instant
    of this one — a closed interval on timestamps has to pick a last microsecond, and
    whichever one it picks is a row that lands outside the sum.
    """

    def test_the_label_is_the_month_the_instant_falls_in(self) -> None:
        label, _, _ = month_window(datetime(2026, 8, 14, 19, 30, tzinfo=UTC))

        assert label == "2026-08"

    def test_the_window_starts_at_the_first_instant_of_the_month(self) -> None:
        _, start, _ = month_window(datetime(2026, 8, 14, 19, 30, tzinfo=UTC))

        assert start == datetime(2026, 8, 1, tzinfo=UTC)

    def test_the_window_ends_where_the_next_month_starts(self) -> None:
        """Half-open, so ``created_at < end``. The alternative is choosing a last
        microsecond, and a run stamped after it is spend nobody counted."""
        _, _, end = month_window(datetime(2026, 8, 14, 19, 30, tzinfo=UTC))

        assert end == datetime(2026, 9, 1, tzinfo=UTC)

    def test_december_rolls_into_the_next_year(self) -> None:
        label, start, end = month_window(datetime(2026, 12, 31, 23, 59, tzinfo=UTC))

        assert label == "2026-12"
        assert start == datetime(2026, 12, 1, tzinfo=UTC)
        assert end == datetime(2027, 1, 1, tzinfo=UTC)

    def test_the_first_instant_of_a_month_belongs_to_that_month(self) -> None:
        # The boundary from the other side: a run stamped exactly at midnight on the first
        # is this month's, not last month's.
        label, start, _ = month_window(datetime(2026, 8, 1, 0, 0, tzinfo=UTC))

        assert label == "2026-08"
        assert start == datetime(2026, 8, 1, tzinfo=UTC)

    def test_an_instant_in_another_zone_is_read_in_utc(self) -> None:
        """Every timestamp in this system is stored with a zone and compared in UTC. A
        deployment whose operator lives in São Paulo still bills in months that begin at
        00:00 UTC, and picking a local month would make the boundary depend on where the
        worker happens to run.
        """
        label, _, _ = month_window(datetime(2026, 9, 1, 0, 30, tzinfo=timezone(timedelta(hours=3))))

        # 00:30 on the first, three hours ahead, is 21:30 on 31 August in UTC.
        assert label == "2026-08"
