"""The ASGI application: logging, CORS, the routers, and ``/health``.

Only the routers that exist are wired. The draft included ``agents`` and ``runs`` — which
Tasks 18 and 19 create — and so could not be imported at all until the end of Task 19,
which left three modules landing with nothing ever run against them. Each of those tasks
added its own ``include_router`` line, and the exhaustive path assertion in
``tests/unit/test_api_app.py`` is what catches a router that was written and never wired.

There is no module-level ``app`` for the same reason, and the server is started with
``uvicorn --factory enxame.api.main:create_app``. Building the application at import time
reads ``Settings``, so the module would be un-importable without a complete environment —
which means a test, or anything else that merely wants to look at the routing table, would
need Postgres credentials to do it. Deferring the build to the factory costs nothing at
startup, since uvicorn calls it immediately, and a misconfigured deployment still fails
before the first request.
"""

from __future__ import annotations

import logging

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from enxame.adapters.redis_bus import RedisEventBus
from enxame.api.routes import agents, runs, tools
from enxame.config import get_settings
from enxame.db.base import get_engine

API_PREFIX = "/api/v1"


def configure_logging() -> None:
    logging.basicConfig(level=get_settings().log_level)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ]
    )


async def postgres_is_reachable() -> bool:
    """Whether a connection can be opened and a statement run on it.

    ``SELECT 1`` rather than merely opening a connection, because ``pool_pre_ping`` can
    hand back a pooled connection whose socket is gone; the round trip is what proves the
    database is answering.
    """
    try:
        async with get_engine().connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 - reporting the outage is the whole job
        return False
    return True


async def redis_is_reachable() -> bool:
    """Whether Redis answers a ping.

    The bus is built *inside* the ``try``, which is the point. Its constructor resolves
    ``REDIS_URL`` through ``Settings`` and hands it to ``redis.from_url`` — so an absent or
    malformed URL raises there, and a version of this that built the bus first would answer
    a health check with a 500. An endpoint whose job is to report an outage must not become
    one.
    """
    bus = None
    try:
        bus = RedisEventBus()
        return await bus.ping()
    except Exception:  # noqa: BLE001 - as above
        return False
    finally:
        if bus is not None:
            await bus.close()


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title="enxame", version="0.1.0")

    app.add_middleware(
        CORSMiddleware,
        # Not a wildcard. Phase 1 has no authentication, so the browser's refusal to send
        # a cross-origin JSON POST without permission is the only thing standing between
        # an arbitrary page and this API; ``*`` grants that permission to every page the
        # operator ever visits. ``allow_credentials`` stays off — there is no cookie or
        # header to send, and the spec rejects credentials alongside a wildcard anyway.
        allow_origins=get_settings().cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(tools.router, prefix=API_PREFIX)
    app.include_router(agents.router, prefix=API_PREFIX)
    app.include_router(runs.router, prefix=API_PREFIX)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        """Report each dependency, never failing on account of one.

        A health endpoint that raises when a dependency is down reports "the API is
        broken" for what is in fact "Redis is down", which is the one distinction anyone
        reads it to make.
        """
        return {"postgres": await postgres_is_reachable(), "redis": await redis_is_reachable()}

    return app
