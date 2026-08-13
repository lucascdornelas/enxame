from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from enxame.config import get_settings


class Base(DeclarativeBase):
    pass


_engine = None
_session_factory = None


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


async def dispose_engine() -> None:
    """Close the pooled connections and forget the engine that held them.

    A pooled asyncpg connection belongs to the event loop it was opened on, and the pool
    outlives any one loop because the engine is a module global. In a server that is the
    right shape — one loop, one pool, for the life of the process. Anywhere a second loop
    follows the first, a connection handed to it raises ``Event loop is closed`` from inside
    the transport, several frames from anything that names a database.

    Both globals are cleared, not just the engine: a session factory bound to a disposed
    engine would keep answering, and hand out sessions on a pool that is gone.

    Awaited rather than synchronous because closing a connection is itself I/O, and it has
    to happen on the loop that owns it — which is why callers run this *before* their loop
    ends rather than after.
    """
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
