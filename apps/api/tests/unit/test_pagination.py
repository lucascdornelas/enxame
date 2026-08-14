"""Tests for the cursor a paginated list hands back.

A cursor is a position, not a page number, and everything worth pinning here follows from
that: it has to survive a round trip byte for byte, it has to be refused rather than
guessed at when it did not come from us, and it has to carry *both* halves of the ordering
key — a cursor on the timestamp alone cannot express "the second of two runs created in the
same microsecond", which is exactly what a tick firing several due triggers produces.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from enxame.api.pagination import decode_cursor, encode_cursor

MOMENT = datetime(2026, 8, 13, 14, 5, 22, 123456, tzinfo=UTC)
RUN_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c1")


def test_a_cursor_round_trips_both_halves_of_the_ordering_key() -> None:
    assert decode_cursor(encode_cursor(MOMENT, RUN_ID)) == (MOMENT, RUN_ID)


def test_the_microsecond_survives() -> None:
    """The whole reason the pair exists.

    Two runs created in the same second are ordinary — a tick fires every due trigger in one
    pass — and a cursor that rounded to the second would either skip the rest of that second
    or replay it for ever.
    """
    later = MOMENT.replace(microsecond=123457)

    assert decode_cursor(encode_cursor(later, RUN_ID)) == (later, RUN_ID)
    assert encode_cursor(later, RUN_ID) != encode_cursor(MOMENT, RUN_ID)


def test_two_runs_at_the_same_instant_get_different_cursors() -> None:
    """The id is the tiebreaker, and without it one of the two is unreachable."""
    other = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c2")

    assert encode_cursor(MOMENT, RUN_ID) != encode_cursor(MOMENT, other)


def test_a_cursor_is_opaque_rather_than_a_readable_pair() -> None:
    """Opaque so nothing outside builds one.

    A client that learned to assemble cursors would be depending on the ordering key, which
    is an implementation detail of the query — and the day it changes, every such client
    breaks in a way this service cannot detect.
    """
    cursor = encode_cursor(MOMENT, RUN_ID)

    assert str(RUN_ID) not in cursor
    assert "2026-08-13" not in cursor


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "not-base64!!",
        # Well-formed base64 of something that is not a cursor.
        "aGVsbG8gd29ybGQ",
        # The right shape with an unparseable timestamp.
        "bm90LWEtZGF0ZXwwMTkyZjBjMC0wMDAwLTcwMDAtODAwMC0wMDAwMDAwMDAwYzE",
    ],
)
def test_a_cursor_we_did_not_issue_is_refused_rather_than_guessed_at(cursor: str) -> None:
    """``None`` so the route can answer 400.

    Starting from the top instead would be worse than an error: a client following
    ``next_cursor`` would be handed the first page again and loop for ever, reading the same
    rows and never reaching the end.
    """
    assert decode_cursor(cursor) is None


def test_a_decoded_timestamp_is_timezone_aware() -> None:
    """It is compared against a ``TIMESTAMPTZ`` column.

    A naive datetime reaching that comparison is either an error from asyncpg or a silent
    reinterpretation in the server's local zone, and the second one shifts the page boundary
    by the offset without anything looking wrong.
    """
    decoded = decode_cursor(encode_cursor(MOMENT, RUN_ID))

    assert decoded is not None
    assert decoded[0].tzinfo is not None
