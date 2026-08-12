"""Tests for the event bus against a real Redis.

What is asserted here is everything the unit tests cannot reach without a server: that a
subscription is registered before the block it opens starts running, that a channel
carries one run and no other, and that a frame the API cannot read leaves the stream
working. Note the absence of a sleep between opening a subscription and publishing to it —
``subscription`` returns only once the server has confirmed the channel, so there is no
window to wait out, and a test that waited one out would be asserting on the length of the
sleep rather than on the bus.

Requires ``REDIS_URL`` to point at a running Redis; ``docker compose up`` provides one.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest
import redis.asyncio as redis

from enxame.adapters.redis_bus import RedisEventBus, RunEventStream, channel_for
from enxame.config import get_settings
from enxame.domain.events import AgentEvent, StepType, Usage

pytestmark = pytest.mark.integration

# Long enough that a busy container is not mistaken for a lost message, short enough that a
# genuinely lost one fails the run instead of hanging it.
DELIVERY_TIMEOUT = 5.0


@pytest.fixture
async def bus() -> AsyncIterator[RedisEventBus]:
    bus = RedisEventBus()
    try:
        yield bus
    finally:
        await bus.close()


def an_event(iteration: int = 1) -> AgentEvent:
    return AgentEvent(
        type=StepType.TEXT,
        iteration=iteration,
        payload={"text": f"reply {iteration}"},
        usage=Usage(input_tokens=3, output_tokens=4),
        duration_ms=17,
    )


async def collect(stream: RunEventStream, count: int) -> list[AgentEvent]:
    """The stream's next ``count`` events, failing the test rather than hanging on none."""

    async def gather() -> list[AgentEvent]:
        received: list[AgentEvent] = []
        async for event in stream:
            received.append(event)
            if len(received) == count:
                break
        return received

    return await asyncio.wait_for(gather(), DELIVERY_TIMEOUT)


async def test_an_event_published_into_a_live_subscription_arrives(
    bus: RedisEventBus,
) -> None:
    run_id = str(uuid.uuid4())
    published = an_event()

    async with bus.subscription(run_id) as stream:
        await bus.publish(run_id, published)
        received = await stream.next_event(timeout=DELIVERY_TIMEOUT)

    assert received == published


async def test_the_iterator_yields_events_in_the_order_they_were_published(
    bus: RedisEventBus,
) -> None:
    run_id = str(uuid.uuid4())

    async with bus.subscription(run_id) as stream:
        await bus.publish(run_id, an_event(1))
        await bus.publish(run_id, an_event(2))
        received = await collect(stream, 2)

    assert [event.iteration for event in received] == [1, 2]


async def test_a_subscription_hears_only_its_own_run(bus: RedisEventBus) -> None:
    """The isolation ``channel_for`` is there for: an operator watching one run must not be
    woken by — or shown — the events of every other run in the deployment."""
    watched, other = str(uuid.uuid4()), str(uuid.uuid4())

    async with bus.subscription(watched) as stream:
        await bus.publish(other, an_event(99))
        await bus.publish(watched, an_event(1))
        received = await stream.next_event(timeout=DELIVERY_TIMEOUT)

    assert received is not None
    assert received.iteration == 1


async def test_events_published_before_the_subscription_are_not_replayed(
    bus: RedisEventBus,
) -> None:
    """The premise the whole API rests on. Pub/sub keeps nothing for a subscriber that was
    not yet connected, which is why a reader that needs both the history and the live
    stream has to subscribe before it reads the history rather than after."""
    run_id = str(uuid.uuid4())
    await bus.publish(run_id, an_event())

    async with bus.subscription(run_id) as stream:
        assert await stream.next_event(timeout=0.5) is None


async def test_a_silent_run_reports_nothing_rather_than_blocking(bus: RedisEventBus) -> None:
    """The bounded wait a reader needs to notice a run that finished without emitting
    again: it comes back empty, and the stream stays usable afterwards."""
    run_id = str(uuid.uuid4())

    async with bus.subscription(run_id) as stream:
        assert await stream.next_event(timeout=0.2) is None
        await bus.publish(run_id, an_event(4))
        received = await stream.next_event(timeout=DELIVERY_TIMEOUT)

    assert received is not None
    assert received.iteration == 4


async def test_an_unreadable_frame_does_not_end_the_stream(bus: RedisEventBus) -> None:
    """Published by a raw client, because that is the real case: something else on the same
    Redis — a worker running a version this API does not know — putting a frame on the
    channel. The run is still working, and the viewer must not be cut off."""
    run_id = str(uuid.uuid4())
    intruder = redis.from_url(get_settings().redis_url, decode_responses=True)

    try:
        async with bus.subscription(run_id) as stream:
            await intruder.publish(channel_for(run_id), '{"not": "an event"}')
            await bus.publish(run_id, an_event(2))
            received = await collect(stream, 1)
    finally:
        await intruder.aclose()

    assert [event.iteration for event in received] == [2]
