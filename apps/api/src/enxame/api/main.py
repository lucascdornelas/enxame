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
import re

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from enxame.adapters.chat_models import PROVIDERS, configured_providers
from enxame.adapters.redis_bus import RedisEventBus
from enxame.api.errors import ApiError, handle_api_error
from enxame.api.routes import (
    agents,
    architect,
    auth,
    blueprints,
    channel_webhooks,
    channels,
    contacts,
    embedding_providers,
    hooks,
    knowledge,
    providers,
    runs,
    stats,
    threads,
    tools,
    topology,
    triggers,
    workspaces,
)
from enxame.config import get_settings
from enxame.db.base import get_engine

API_PREFIX = "/api/v1"

logger = structlog.get_logger(__name__)


class RedactHookTokens(logging.Filter):
    """Replace a webhook token in any log record with a placeholder.

    ``POST /hooks/{token}`` carries the credential in its path, which is the design's
    decision (§4.4) and the reason this class exists. uvicorn's access logger writes the full
    path of every request, so without this the token is in the deployment's logs from the
    first delivery — and from there in whatever ships them, in the reverse proxy's own log,
    and in front of anyone with read access to either. Rotating it (``POST
    /triggers/{id}/token``) is the other half; this is the half that stops the leak.

    Installed on the root logger rather than only on ``uvicorn.access``, because the point is
    to cover handlers nobody has thought about yet — a proxy middleware, a future request
    log, an exception whose message happens to contain the URL. A filter on the *logger*
    rather than on a handler so it applies before formatting, where the path is still an
    argument this can rewrite.
    """

    # Everything up to the next slash, question mark or whitespace. A token is urlsafe base64
    # and contains none of them, so this cannot swallow a path segment that follows.
    PATH = re.compile(r"(/hooks/)[^/\s?\"']+")
    PLACEHOLDER = r"\1{token}"

    def _redact(self, value: object) -> object:
        return self.PATH.sub(self.PLACEHOLDER, value) if isinstance(value, str) else value

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._redact(arg) for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: self._redact(arg) for key, arg in record.args.items()}
        # Always ``True``: this filter edits records, it does not drop them. A redaction that
        # silently discarded a line would hide the requests it was meant to make safe to log.
        return True


def configure_logging() -> None:
    logging.basicConfig(level=get_settings().log_level)
    redaction = RedactHookTokens()
    logging.getLogger().addFilter(redaction)
    # Named explicitly as well as at the root: uvicorn's access logger is created with
    # ``propagate`` left on but has its own handler, and a filter attached to the root logger
    # is consulted only for records that reach it. This is the one that actually writes the
    # path on every request.
    logging.getLogger("uvicorn.access").addFilter(redaction)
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


def warn_if_no_provider_is_configured() -> None:
    """Say once, at startup, that no agent will be creatable — and do not refuse to boot.

    Both keys became optional together, which removed the guarantee that a booting process
    could call *something*. Restoring it as a hard failure was rejected. This process also
    serves ``/health``, the tool registry and every read of a past run, none of which needs a
    provider — so refusing to start turns a deployment that is merely missing a line in
    ``.env`` into a total outage, and it takes down the one endpoint an operator would use to
    find out why, which is the same argument ``health`` already makes about Redis.

    What is left is not weaker for being three softer checks in the places the answer is
    actually needed: this line at startup, ``GET /providers`` for the interface, and a 422
    from ``AgentCreate`` naming the missing variable for whoever tries anyway. A warning is
    also the only one of the three that reaches an operator who never opens the interface.
    """
    if configured_providers():
        return
    logger.warning(
        "provider.none_configured",
        detail="no chat provider has a key; agent creation will be refused",
        set_one_of=sorted(spec.key_env_var for spec in PROVIDERS.values()),
    )


def create_app() -> FastAPI:
    configure_logging()
    warn_if_no_provider_is_configured()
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

    # Registered before the routers only for readability; Starlette consults the registry at
    # request time, so order buys nothing. What it must not do is stay unregistered — an
    # ``ApiError`` with no handler is a 500 with a stack trace where a 409 belonged, which is
    # what ``tests/unit/test_api_errors.py`` builds the real application to rule out.
    app.add_exception_handler(ApiError, handle_api_error)

    app.include_router(auth.router, prefix=API_PREFIX)
    app.include_router(tools.router, prefix=API_PREFIX)
    app.include_router(agents.router, prefix=API_PREFIX)
    app.include_router(runs.router, prefix=API_PREFIX)
    app.include_router(providers.router, prefix=API_PREFIX)
    app.include_router(triggers.router, prefix=API_PREFIX)
    app.include_router(knowledge.router, prefix=API_PREFIX)
    app.include_router(embedding_providers.router, prefix=API_PREFIX)
    app.include_router(stats.router, prefix=API_PREFIX)
    app.include_router(topology.router, prefix=API_PREFIX)
    app.include_router(workspaces.router, prefix=API_PREFIX)
    app.include_router(blueprints.router, prefix=API_PREFIX)
    app.include_router(channels.router, prefix=API_PREFIX)
    app.include_router(contacts.router, prefix=API_PREFIX)
    app.include_router(threads.router, prefix=API_PREFIX)
    app.include_router(architect.router, prefix=API_PREFIX)
    # Under the versioned prefix even though an external sender calls it, unlike ``hooks``.
    # The distinction is who writes the URL down: a hook URL is pasted into an arbitrary
    # sender's configuration by an operator, while a channel's webhook URL is registered with
    # one of four named vendors through their API — so renumbering it is a migration we can
    # actually perform, and the path stays with the channel routes it shares a prefix with.
    app.include_router(channel_webhooks.router, prefix=API_PREFIX)
    # Deliberately without the prefix (§6.4). This path is pasted into somebody else's system
    # and is not part of the interface's versioned API — see ``routes.hooks``.
    app.include_router(hooks.router)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        """Report each dependency, never failing on account of one.

        A health endpoint that raises when a dependency is down reports "the API is
        broken" for what is in fact "Redis is down", which is the one distinction anyone
        reads it to make.
        """
        return {"postgres": await postgres_is_reachable(), "redis": await redis_is_reachable()}

    return app
