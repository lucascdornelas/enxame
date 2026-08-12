"""What a route asks FastAPI for, and who closes it afterwards.

Both dependencies hand over something that owns a connection, and both are written as
generators so the closing is FastAPI's job rather than each handler's. A session that is
not returned to the pool and a Redis client that is not closed cost one connection per
request, and neither failure is visible until the pool is empty.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.redis_bus import RedisEventBus
from enxame.db.base import get_session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    """One session per request, as the unit of work the repositories borrow.

    Nothing commits here. A handler that writes more than one table has to decide where
    its transaction ends, and a dependency that committed on the way out would end it for
    them — after the response body had already been built.
    """
    async with get_session_factory()() as session:
        yield session


async def get_bus() -> AsyncIterator[RedisEventBus]:
    """A bus for the duration of one request, closed even if the handler raises.

    Per request rather than a shared module-level client: the only consumer is the SSE
    stream, whose request lasts as long as the run it is watching, so the pool this opens
    is held exactly while it is being used. That stops being the right trade the moment a
    short request depends on it — see the Task 20 notes.
    """
    bus = RedisEventBus()
    try:
        yield bus
    finally:
        await bus.close()


# Annotated aliases rather than ``= Depends(...)`` in each signature: a call in an argument
# default is evaluated once at import and shared by every request, which is harmless for
# ``Depends`` and a bug for anything else — so the linter refuses the whole shape, and this
# is the spelling FastAPI documents for saying the same thing once.
SessionDep = Annotated[AsyncSession, Depends(get_session)]
BusDep = Annotated[RedisEventBus, Depends(get_bus)]
