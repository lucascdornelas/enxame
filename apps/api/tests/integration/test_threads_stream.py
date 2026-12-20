"""Integration tests for the operational threads event stream over Redis.

Asserts continuous event delivery over Redis Pub/Sub and workspace isolation.
Requires REDIS_URL to point at a running Redis (marker: integration).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator

import pytest

from enxame.adapters.redis_bus import RedisEventBus
from enxame.domain.events import ThreadEvent, ThreadEventType

pytestmark = pytest.mark.integration

DELIVERY_TIMEOUT = 5.0


@pytest.fixture
async def bus() -> AsyncIterator[RedisEventBus]:
    bus = RedisEventBus()
    try:
        yield bus
    finally:
        await bus.close()


async def test_redis_threads_subscription_delivers_event(bus: RedisEventBus) -> None:
    workspace_id = str(uuid.uuid4())
    thread_id = str(uuid.uuid4())

    event = ThreadEvent(
        type=ThreadEventType.MESSAGE_CREATED,
        workspace_id=workspace_id,
        thread_id=thread_id,
        channel_id=str(uuid.uuid4()),
        message_id=str(uuid.uuid4()),
        direction="inbound",
        role="user",
        content_snippet="Integration test message",
        status="open",
        external_contact_id="+5511999999999",
    )

    async with bus.thread_subscription(workspace_id) as stream:
        await bus.publish_thread_event(workspace_id, event)
        received = await asyncio.wait_for(
            stream.next_event(timeout=DELIVERY_TIMEOUT), timeout=DELIVERY_TIMEOUT
        )

    assert received is not None
    assert received.type == ThreadEventType.MESSAGE_CREATED
    assert received.thread_id == thread_id
    assert received.content_snippet == "Integration test message"


async def test_redis_threads_isolation_across_workspaces(bus: RedisEventBus) -> None:
    ws_1 = str(uuid.uuid4())
    ws_2 = str(uuid.uuid4())

    event = ThreadEvent(
        type=ThreadEventType.THREAD_UPDATED,
        workspace_id=ws_2,
        thread_id=str(uuid.uuid4()),
        status="closed",
    )

    async with bus.thread_subscription(ws_1) as stream_1:
        await bus.publish_thread_event(ws_2, event)
        received = await stream_1.next_event(timeout=0.3)
        assert received is None
