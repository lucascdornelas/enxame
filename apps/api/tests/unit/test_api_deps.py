"""Tests for the request-scoped dependencies.

Both hand over something that holds a connection, so the assertion worth making of each is
that it is released — including on the path where the handler raised, which is the one a
leak hides behind. Neither test opens a socket: what is under test is the generator's
shape, not the client it builds.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from enxame.api import deps


class FakeSession:
    def __init__(self) -> None:
        self.closed = False


class FakeBus:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def session_factory(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    session = FakeSession()

    @asynccontextmanager
    async def opened() -> AsyncIterator[FakeSession]:
        try:
            yield session
        finally:
            session.closed = True

    monkeypatch.setattr(deps, "get_session_factory", lambda: opened)
    return session


async def test_the_session_is_returned_to_the_pool(session_factory: FakeSession) -> None:
    generator = deps.get_session()
    assert await generator.__anext__() is session_factory
    assert session_factory.closed is False

    with pytest.raises(StopAsyncIteration):
        await generator.__anext__()

    assert session_factory.closed is True


async def test_the_session_is_returned_even_when_the_handler_raised(
    session_factory: FakeSession,
) -> None:
    """FastAPI throws the handler's exception into the dependency, and it must still close.

    A session leaked per failing request empties the pool, and the symptom is a whole API
    that stops answering some time after the requests that broke it.
    """
    generator = deps.get_session()
    await generator.__anext__()

    with pytest.raises(RuntimeError):
        await generator.athrow(RuntimeError("the handler failed"))

    assert session_factory.closed is True


async def test_the_bus_is_closed_after_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    buses: list[FakeBus] = []

    def build(*args: Any, **kwargs: Any) -> FakeBus:
        bus = FakeBus()
        buses.append(bus)
        return bus

    monkeypatch.setattr(deps, "RedisEventBus", build)

    generator = deps.get_bus()
    await generator.__anext__()
    assert buses[0].closed is False

    with pytest.raises(StopAsyncIteration):
        await generator.__anext__()

    assert buses[0].closed is True


async def test_the_bus_is_closed_even_when_the_stream_was_torn_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A viewer closing the tab cancels the SSE handler, and the client must not survive it."""
    bus = FakeBus()
    monkeypatch.setattr(deps, "RedisEventBus", lambda *a, **k: bus)

    generator = deps.get_bus()
    await generator.__anext__()

    with pytest.raises(RuntimeError):
        await generator.athrow(RuntimeError("client went away"))

    assert bus.closed is True
