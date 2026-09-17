"""The live event bus: one run's events, from the worker that produces them to whoever
is watching.

Redis pub/sub has no buffer and no replay — a message exists only for the subscribers
connected at the instant it is published. That is the right trade here, because the
durable history is the ``run_steps`` table (spec §6.2) and the bus only has to carry the
frames a viewer would otherwise have to poll for. What it does impose is an ordering
obligation on the reader: subscribe *after* reading the history and everything published
in between is gone. In Phase 1's SSE stream that window is worse than a missing frame,
because the stream's only exit is a terminal check that runs after an event arrives — a
run that finishes inside the window leaves the client waiting on an event that will never
be published, on a connection nothing will close.

``subscription`` exists so that the safe order is the only one this module offers: it
hands back a stream the server has already confirmed, letting the caller subscribe first
and read the history second, at which point nothing the history missed can be lost. The
cost is the mirror image of the bug — a step written before the history read and published
after the subscription went live is delivered twice — so a caller that merges the two
sources needs a key to deduplicate on, and the only trustworthy one is the ordinal the
database assigned to the step, not a count the reader kept for itself.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import redis.asyncio as redis
import structlog
from pydantic import ValidationError
from redis.asyncio.client import PubSub

from enxame.config import get_settings
from enxame.domain.events import AgentEvent, ThreadEvent

logger = structlog.get_logger(__name__)


def channel_for(run_id: str) -> str:
    """The channel one run's events travel on.

    One channel per run, rather than a single stream of every event with the run id in the
    payload: with one channel Redis would fan every frame of every run out to every open
    viewer, each of which would then discard almost all of them — and a viewer would be
    woken thousands of times to learn nothing about the run it is watching.
    """
    return f"run:{run_id}:events"


def threads_channel_for(workspace_id: uuid.UUID | str) -> str:
    """The channel operational thread events for a workspace travel on."""
    return f"workspace:{workspace_id}:threads"


def encode_event(event: AgentEvent) -> str:
    """The wire form of an event, paired with ``decode_event``.

    A named counterpart rather than a ``model_dump_json`` call inlined into ``publish``,
    so that the round trip the bus rests on can be exercised end to end without a Redis
    to carry it.
    """
    return event.model_dump_json()


def encode_thread_event(event: ThreadEvent) -> str:
    """The wire form of a thread event."""
    return event.model_dump_json()


def decode_thread_event(message: Mapping[str, Any] | None) -> ThreadEvent | None:
    """The thread event a pub/sub message carries, or None if undecodable or control frame."""
    if message is None or message.get("type") != "message":
        return None
    try:
        raw = message.get("data")
        if isinstance(raw, (str, bytes)):
            return ThreadEvent.model_validate_json(raw)
        if isinstance(raw, dict):
            return ThreadEvent.model_validate(raw)
        return None
    except ValidationError:
        logger.warning(
            "bus.undecodable_thread_message", channel=message.get("channel"), exc_info=True
        )
        return None


def decode_event(message: Mapping[str, Any] | None) -> AgentEvent | None:
    """The event a pub/sub message carries, or ``None`` when it carries none.

    Three things reach a subscriber that are not events, and none of them is a failure:
    nothing at all, when a bounded wait expires; the server's own subscribe and unsubscribe
    confirmations; and — the case worth the ``try`` — a payload this version cannot read.
    Anything with the Redis connection can publish to the channel, and a worker deployed
    ahead of the API publishing a field this API does not know produces exactly that.
    Letting ``ValidationError`` out would end the subscriber's loop and drop a live run's
    stream over a single frame, so the frame is logged and dropped instead; whatever it
    described was written to the run's history before it was ever published.
    """
    if message is None or message.get("type") != "message":
        return None
    try:
        return AgentEvent.model_validate_json(message.get("data"))
    except ValidationError:
        logger.warning("bus.undecodable_message", channel=message.get("channel"), exc_info=True)
        return None


async def _wait_until_subscribed(pubsub: PubSub, channel: str) -> None:
    """Block until the server confirms the subscription is registered.

    The confirmation arrives as a message like any other — ``{"type": "subscribe", ...}``
    — which a filter written as ``type != "message"`` discards in silence, taking the only
    readiness signal the protocol offers with it. Nothing published on the channel can
    arrive ahead of it, because the connection carried no subscription until the server
    sent it; and Redis executes commands in order, so once it is in hand every PUBLISH the
    server accepts afterwards reaches this connection.
    """
    while True:
        message = await pubsub.get_message(timeout=None)
        if message is None:
            continue
        if message.get("type") == "subscribe" and message.get("channel") == channel:
            return


class RunEventStream:
    """The live events of one run, on a subscription the server has already confirmed.

    Obtained from ``RedisEventBus.subscription`` and valid only inside it: leaving that
    block closes the connection underneath this object.
    """

    def __init__(self, pubsub: PubSub) -> None:
        self._pubsub = pubsub

    async def next_event(self, timeout: float | None = None) -> AgentEvent | None:
        """The next frame, or ``None`` if the timeout expired without one arriving."""
        return decode_event(await self._pubsub.get_message(timeout=timeout))

    async def __aiter__(self) -> AsyncIterator[AgentEvent]:
        """Every event, waiting indefinitely for each — for readers whose only exit is one."""
        while True:
            event = await self.next_event()
            if event is not None:
                yield event


class ThreadEventStream:
    """The live thread events of one workspace, on a subscription the server has already confirmed.

    Obtained from ``RedisEventBus.thread_subscription`` and valid only inside it.
    """

    def __init__(self, pubsub: PubSub) -> None:
        self._pubsub = pubsub

    async def next_event(self, timeout: float | None = None) -> ThreadEvent | None:
        """The next thread event, or None when this wait produced none."""
        return decode_thread_event(await self._pubsub.get_message(timeout=timeout))

    async def __aiter__(self) -> AsyncIterator[ThreadEvent]:
        """Every thread event, waiting indefinitely for each."""
        while True:
            event = await self.next_event()
            if event is not None:
                yield event


class RedisEventBus:
    """Publishes a run's events and lets a viewer follow them live."""

    def __init__(self, url: str | None = None) -> None:
        self._client = redis.from_url(url or get_settings().redis_url, decode_responses=True)

    async def publish(self, run_id: str, event: AgentEvent) -> None:
        await self._client.publish(channel_for(run_id), encode_event(event))

    async def publish_thread_event(
        self, workspace_id: uuid.UUID | str, event: ThreadEvent | dict[str, Any]
    ) -> None:
        """Publish an operational thread event to the workspace threads channel."""
        channel = threads_channel_for(workspace_id)
        if isinstance(event, ThreadEvent):
            payload = encode_thread_event(event)
        else:
            payload = json.dumps(event, default=str)
        await self._client.publish(channel, payload)

    async def ping(self) -> bool:
        """Whether the server answered — for ``/health``, which has no run to publish.

        Here rather than in the health endpoint reaching for ``_client`` directly: the
        client is this class's own connection, and a caller that unwraps it is a caller
        that keeps working only for as long as the attribute keeps its name. Failures are
        left to propagate, because a health check that wants ``false`` and a stream that
        wants the error cannot both be served by a swallowed exception.
        """
        return bool(await self._client.ping())

    @asynccontextmanager
    async def subscription(self, run_id: str) -> AsyncIterator[RunEventStream]:
        """A subscription that is live before the block runs and closed after it.

        A context manager rather than the async generator of events it would be natural to
        write, because *when* the subscription is established has to be the caller's
        decision. A generator subscribes on the first ``__anext__``, which is the caller's
        first attempt to read an event — by then it has read the run's history, and the
        events published while it was doing so were delivered to nobody.
        """
        channel = channel_for(run_id)
        pubsub = self._client.pubsub()
        try:
            await pubsub.subscribe(channel)
            await _wait_until_subscribed(pubsub, channel)
            yield RunEventStream(pubsub)
        finally:
            await pubsub.aclose()

    @asynccontextmanager
    async def thread_subscription(
        self, workspace_id: uuid.UUID | str
    ) -> AsyncIterator[ThreadEventStream]:
        """A subscription to workspace thread events that is live before the block runs."""
        channel = threads_channel_for(workspace_id)
        pubsub = self._client.pubsub()
        try:
            await pubsub.subscribe(channel)
            await _wait_until_subscribed(pubsub, channel)
            yield ThreadEventStream(pubsub)
        finally:
            await pubsub.aclose()

    async def close(self) -> None:
        await self._client.aclose()


async def publish_workspace_thread_event(
    workspace_id: uuid.UUID | str,
    event: ThreadEvent | dict[str, Any],
    *,
    bus: Any | None = None,
    url: str | None = None,
) -> None:
    """Publish an operational thread event to Redis, failing soft if Redis is unreachable."""
    if bus is not None and hasattr(bus, "publish_thread_event"):
        await bus.publish_thread_event(workspace_id, event)
        return

    try:
        temp_bus = RedisEventBus(url=url)
        try:
            await temp_bus.publish_thread_event(workspace_id, event)
        finally:
            await temp_bus.close()
    except (redis.RedisError, OSError) as exc:
        logger.warning(
            "thread_event.publish_failed",
            workspace_id=str(workspace_id),
            error=str(exc),
        )

