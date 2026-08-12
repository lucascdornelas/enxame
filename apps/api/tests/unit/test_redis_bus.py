"""Tests for the parts of the event bus that do not need a Redis to be true.

The channel name and the encode/decode round trip are the whole contract between a worker
publishing an event and a viewer reading it back, and neither of them touches a socket.
What is left — that a subscription is live before the block it opens, that a bad frame does
not end a real stream — is about a real server's behaviour, and is asserted in
``tests/integration/test_redis_bus.py`` rather than against a stand-in that would only
report what it was written to report.
"""

from __future__ import annotations

import pytest
from structlog.testing import capture_logs

from enxame.adapters.redis_bus import RedisEventBus, channel_for, decode_event, encode_event
from enxame.domain.events import AgentEvent, StepType, Usage


def message(data: object, channel: str = "run:r1:events") -> dict[str, object]:
    """A published pub/sub frame as redis-py hands it over."""
    return {"type": "message", "pattern": None, "channel": channel, "data": data}


def test_channel_is_named_after_the_run() -> None:
    assert channel_for("r1") == "run:r1:events"


def test_runs_do_not_share_a_channel() -> None:
    assert channel_for("r1") != channel_for("r2")


def test_round_trip_preserves_the_whole_event() -> None:
    """Every field, not just the payload: usage feeds the run's billing totals and
    ``duration_ms`` the operator's timeline, and a serialization that quietly dropped
    either would still deliver a plausible-looking event."""
    event = AgentEvent(
        type=StepType.TOOL_CALL,
        iteration=3,
        payload={"name": "lookup_order", "input": {"id": 42, "tags": ["a", "b"]}},
        usage=Usage(input_tokens=11, output_tokens=7, cache_read_tokens=5),
        duration_ms=1234,
    )

    assert decode_event(message(encode_event(event))) == event


def test_an_expired_wait_is_not_an_event() -> None:
    """``None`` is what a bounded read returns when nothing arrived."""
    assert decode_event(None) is None


@pytest.mark.parametrize("kind", ["subscribe", "unsubscribe"])
def test_control_frames_are_not_events(kind: str) -> None:
    assert decode_event({"type": kind, "channel": "run:r1:events", "data": 1}) is None


@pytest.mark.parametrize(
    "data",
    [
        "not json at all",
        "{}",
        '{"type": "no-such-step-type", "iteration": 1}',
        '{"iteration": 1, "payload": {}}',
        None,
        123,
    ],
    ids=["not-json", "empty", "unknown-type", "missing-type", "no-data", "not-a-string"],
)
def test_an_unreadable_frame_is_dropped_rather_than_raised(data: object) -> None:
    """Anything holding the connection can publish to the channel, and a subscriber that
    raised on one bad frame would drop the stream of a run that is still working."""
    assert decode_event(message(data)) is None


def test_an_unreadable_frame_is_reported() -> None:
    """Dropped, but never in silence: a version skew between worker and API shows up here
    first, and a silent drop would look exactly like a run that stopped emitting."""
    with capture_logs() as logs:
        decode_event(message("not json at all"))

    assert [entry["event"] for entry in logs] == ["bus.undecodable_message"]
    assert logs[0]["channel"] == "run:r1:events"


class FakeClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def ping(self) -> bool:
        if self.error is not None:
            raise self.error
        return True


def bus_with(client: FakeClient) -> RedisEventBus:
    """A bus over a scripted client, built without resolving ``REDIS_URL``."""
    bus = RedisEventBus.__new__(RedisEventBus)
    bus._client = client
    return bus


async def test_ping_reports_that_the_server_answered() -> None:
    """``/health`` needs an answer from the bus, not from its connection attribute.

    The endpoint used to call ``bus._client.ping()``, which kept working only for as long
    as that attribute kept its name.
    """
    assert await bus_with(FakeClient()).ping() is True


async def test_ping_lets_a_failure_out() -> None:
    """Swallowed here, the health check could not tell an outage from a healthy server."""
    with pytest.raises(OSError, match="connection refused"):
        await bus_with(FakeClient(OSError("connection refused"))).ping()


def test_control_frames_are_dropped_in_silence() -> None:
    """They are the protocol working, not a fault; logging them would put one line per
    subscription into the operator's log and train them to ignore the ones that matter."""
    with capture_logs() as logs:
        decode_event({"type": "subscribe", "channel": "run:r1:events", "data": 1})
        decode_event(None)

    assert logs == []
