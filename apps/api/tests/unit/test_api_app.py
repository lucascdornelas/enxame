"""Tests for the application itself: what it exposes, who may call it, and ``/health``.

None of this needs a server. The application is built in process and driven over
``ASGITransport``, so what is exercised is the real middleware stack and the real routing
table — the parts that decide whether a browser may talk to this API at all, and whether a
health check can still answer when the things it reports on are down. That last one is not
a simulation here: this suite runs on a machine with no Postgres and no Redis, which is
precisely the condition ``/health`` exists to describe.

What is deferred to the integration suite is everything that needs a dependency to be
*up*: the true branches of both probes against real servers, and the CORS configuration as
an actual browser applies it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.config import get_settings

# Port 1 is reserved and nothing listens on it, so both of these refuse immediately
# rather than waiting out a connection timeout.
UNREACHABLE_POSTGRES = "postgresql+asyncpg://u:p@127.0.0.1:1/enxame"
UNREACHABLE_REDIS = "redis://127.0.0.1:1/0"

FRONTEND_ORIGIN = "http://localhost:3000"
HOSTILE_ORIGIN = "https://evil.example"


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The application module, with the environment ``create_app`` needs to run.

    The module imports without any of this — that is the point of the factory — but
    building an application reads ``Settings``, whose mandatory fields come from the
    process environment. Both dependencies are pointed at a port nothing listens on, which
    is what the ``/health`` tests below are about.

    The engine and session factory are module globals built once and kept. A test that
    points one at an unreachable host would otherwise hand that engine to every test that
    ran afterwards, so they are reset around each one.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", UNREACHABLE_POSTGRES)
    monkeypatch.setenv("REDIS_URL", UNREACHABLE_REDIS)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    from enxame.db import base

    monkeypatch.setattr(base, "_engine", None)
    monkeypatch.setattr(base, "_session_factory", None)
    get_settings.cache_clear()
    return main


def client(app: Any) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


class FakeConnection:
    def __init__(self, statements: list[str]) -> None:
        self._statements = statements

    async def execute(self, statement: Any) -> None:
        self._statements.append(str(statement))


class FakeEngine:
    """An engine that connects and answers, for the branch no laptop can reach."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def connect(self) -> Any:
        @asynccontextmanager
        async def opened() -> AsyncIterator[FakeConnection]:
            yield FakeConnection(self.statements)

        return opened()


async def answers_yes() -> bool:
    """A dependency probe stubbed out where the test under way is about something else."""
    return True


class FakeBus:
    """A bus that answers a ping as told, recording that it was closed."""

    def __init__(self, *, pong: bool = True, error: Exception | None = None) -> None:
        self.closed = False
        self._pong = pong
        self._error = error

    async def ping(self) -> bool:
        if self._error is not None:
            raise self._error
        return self._pong

    async def close(self) -> None:
        self.closed = True


def test_the_application_builds_with_nothing_running(api: ModuleType) -> None:
    """The draft wired routers from Tasks 18 and 19, so this line could not run at all.

    An application that cannot be constructed until two later tasks land is an application
    nothing is asserted about until then — and three modules would have shipped unexercised.
    """
    assert api.create_app().title == "enxame"


def test_the_routes_are_published_under_the_versioned_prefix(api: ModuleType) -> None:
    """The prefix is a contract with the frontend, and it is applied at wiring time.

    Asserted through the OpenAPI document rather than by reading ``app.routes``, because
    the document is what the frontend and any generated client are built from. The set is
    exhaustive so that a router nobody wired — the failure mode this file was written
    around — is a failure here rather than a 404 the frontend discovers.
    """
    paths = api.create_app().openapi()["paths"]

    assert set(paths) == {
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/auth/me",
        "/api/v1/auth/config",
        "/api/v1/auth/social",
        "/api/v1/tools",
        "/api/v1/tools/{tool_id}",
        "/api/v1/tools/{tool_id}/test",
        "/api/v1/agents",
        "/api/v1/agents/{agent_id}",
        "/api/v1/agents/{agent_id}/run",
        "/api/v1/agents/{agent_id}/resume",
        "/api/v1/runs",
        "/api/v1/runs/{run_id}",
        "/api/v1/runs/{run_id}/feedback",
        "/api/v1/runs/{run_id}/promote-to-knowledge",
        "/api/v1/runs/{run_id}/events",
        "/api/v1/runs/{run_id}/cancel",
        "/api/v1/contacts/{contact_id}/memories",
        "/api/v1/contacts/{contact_id}/memories/{memory_id}",
        "/api/v1/providers",
        "/api/v1/providers/{provider}/probe",
        "/api/v1/triggers",
        "/api/v1/triggers/preview",
        "/api/v1/triggers/{trigger_id}",
        "/api/v1/triggers/{trigger_id}/fire",
        "/api/v1/triggers/{trigger_id}/token",
        "/api/v1/knowledge-bases",
        "/api/v1/knowledge-bases/{base_id}",
        "/api/v1/knowledge-bases/{base_id}/documents",
        "/api/v1/knowledge-bases/{base_id}/documents/{document_id}",
        "/api/v1/knowledge-bases/{base_id}/documents/{document_id}/reingest",
        "/api/v1/knowledge-bases/{base_id}/search",
        "/api/v1/embedding-providers",
        "/api/v1/stats/overview",
        "/api/v1/topology",
        "/api/v1/workspaces",
        "/api/v1/workspaces/current",
        "/api/v1/workspaces/export-blueprint",
        "/api/v1/workspaces/import-blueprint",
        "/api/v1/workspaces/{workspace_id}/members",
        "/api/v1/workspaces/{workspace_id}/members/invite",
        "/api/v1/workspaces/{workspace_id}/members/{member_id}",
        "/api/v1/workspaces/{id_or_slug}",
        "/api/v1/blueprints/templates",
        "/api/v1/blueprints/templates/{slug}",
        "/api/v1/channels",
        "/api/v1/channels/{channel_id}",
        "/api/v1/channels/{channel_id}/webhook",
        "/api/v1/channels/{channel_id}/simulate",
        "/api/v1/threads",
        "/api/v1/threads/stream",
        "/api/v1/threads/{thread_id}",
        "/api/v1/threads/{thread_id}/messages",
        "/api/v1/threads/{thread_id}/status",
        "/api/v1/threads/{thread_id}/assign",
        "/api/v1/threads/{thread_id}/reply",
        "/api/v1/architect/sessions",
        "/api/v1/architect/sessions/{session_id}",
        "/api/v1/architect/sessions/{session_id}/chat",
        # Outside the versioned prefix on purpose (§6.4): this one is pasted into somebody
        # else's webhook configuration, so it is not a path to renumber.
        "/hooks/{token}",
        "/health",
    }
    assert set(paths["/api/v1/tools"]) == {"get", "post"}
    assert set(paths["/api/v1/tools/{tool_id}"]) == {"delete", "patch"}
    assert set(paths["/api/v1/agents"]) == {"get", "post"}
    assert set(paths["/api/v1/agents/{agent_id}"]) == {"get", "patch", "delete"}
    assert set(paths["/api/v1/agents/{agent_id}/run"]) == {"post"}
    assert set(paths["/api/v1/agents/{agent_id}/resume"]) == {"post"}
    assert set(paths["/api/v1/runs"]) == {"get"}
    assert set(paths["/api/v1/runs/{run_id}"]) == {"get"}
    assert set(paths["/api/v1/runs/{run_id}/feedback"]) == {"get", "post"}
    assert set(paths["/api/v1/runs/{run_id}/promote-to-knowledge"]) == {"post"}
    assert set(paths["/api/v1/runs/{run_id}/events"]) == {"get"}
    assert set(paths["/api/v1/runs/{run_id}/cancel"]) == {"post"}
    assert set(paths["/api/v1/contacts/{contact_id}/memories"]) == {"get", "post", "delete"}
    assert set(paths["/api/v1/contacts/{contact_id}/memories/{memory_id}"]) == {
        "patch",
        "put",
        "delete",
    }
    assert set(paths["/api/v1/providers"]) == {"get"}
    assert set(paths["/api/v1/providers/{provider}/probe"]) == {"post"}
    assert set(paths["/api/v1/triggers"]) == {"get", "post"}
    assert set(paths["/api/v1/triggers/{trigger_id}"]) == {"get", "patch", "delete"}
    assert set(paths["/api/v1/triggers/{trigger_id}/fire"]) == {"post"}
    assert set(paths["/api/v1/triggers/{trigger_id}/token"]) == {"post"}
    assert set(paths["/api/v1/triggers/preview"]) == {"post"}
    assert set(paths["/api/v1/knowledge-bases"]) == {"get", "post"}
    assert set(paths["/api/v1/knowledge-bases/{base_id}"]) == {"patch", "delete"}
    assert set(paths["/api/v1/knowledge-bases/{base_id}/documents"]) == {"get", "post"}
    assert set(paths["/api/v1/knowledge-bases/{base_id}/documents/{document_id}"]) == {"delete"}
    assert set(paths["/api/v1/knowledge-bases/{base_id}/documents/{document_id}/reingest"]) == {
        "post"
    }
    assert set(paths["/api/v1/knowledge-bases/{base_id}/search"]) == {"get"}
    assert set(paths["/api/v1/embedding-providers"]) == {"get"}
    assert set(paths["/api/v1/stats/overview"]) == {"get"}
    assert set(paths["/api/v1/topology"]) == {"get"}
    assert set(paths["/api/v1/workspaces"]) == {"get", "post"}
    assert set(paths["/api/v1/workspaces/current"]) == {"get"}
    assert set(paths["/api/v1/workspaces/export-blueprint"]) == {"get"}
    assert set(paths["/api/v1/workspaces/import-blueprint"]) == {"post"}
    assert set(paths["/api/v1/workspaces/{workspace_id}/members"]) == {"get"}
    assert set(paths["/api/v1/workspaces/{workspace_id}/members/invite"]) == {"post"}
    assert set(paths["/api/v1/workspaces/{workspace_id}/members/{member_id}"]) == {
        "patch",
        "delete",
    }
    assert set(paths["/api/v1/workspaces/{id_or_slug}"]) == {"get"}
    assert set(paths["/api/v1/blueprints/templates"]) == {"get"}
    assert set(paths["/api/v1/blueprints/templates/{slug}"]) == {"get"}
    assert set(paths["/api/v1/channels"]) == {"get", "post"}
    assert set(paths["/api/v1/channels/{channel_id}"]) == {"get", "patch", "delete"}
    assert set(paths["/api/v1/channels/{channel_id}/webhook"]) == {"get", "post"}
    assert set(paths["/api/v1/channels/{channel_id}/simulate"]) == {"post"}
    assert set(paths["/api/v1/architect/sessions"]) == {"get", "post"}
    assert set(paths["/api/v1/architect/sessions/{session_id}"]) == {"get", "patch", "delete"}
    assert set(paths["/api/v1/architect/sessions/{session_id}/chat"]) == {"post"}
    assert set(paths["/hooks/{token}"]) == {"post"}


def test_importing_the_application_costs_neither_settings_nor_the_worker_stack() -> None:
    """In a clean interpreter, because this file's own imports have already happened.

    ``main`` is imported at the top of every API test module, so by the time anything here
    runs the import has succeeded once and nothing in process can ask again — and both
    halves are properties of that first import.

    *No settings.* Building the application reads ``Settings``; importing the module must
    not, which is the whole reason there is a factory instead of a module-level ``app``.

    *No worker stack.* ``enxame.tasks.runs`` is the worker's composition root and pulls in
    LangGraph, the Redis bus and the HTTP executor. A route that imported the Celery task at
    module scope would build all of it inside the web process, which never executes a graph
    — and a broken install of any of them would then take ``/health`` down with it, the one
    endpoint that exists to report what is broken. ``langchain_core`` is deliberately absent
    too: ``api.schemas`` reads the provider allow-list off ``adapters.chat_models``, which
    keeps its own client import behind ``TYPE_CHECKING`` so that costs nothing either.
    """
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in {"ANTHROPIC_API_KEY", "DATABASE_URL", "REDIS_URL"}
    }
    heavy = ("langgraph", "celery", "langchain_core", "langchain_anthropic")
    program = (
        f"import sys, enxame.api.main;print([name for name in {heavy!r} if name in sys.modules])"
    )
    # An empty working directory: ``Settings`` reads a ``.env`` relative to it, which would
    # otherwise supply the very variables this test is removing.
    with tempfile.TemporaryDirectory() as empty:
        result = subprocess.run(
            [sys.executable, "-c", program],
            env=environment,
            cwd=empty,
            capture_output=True,
            text=True,
            check=False,
        )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"


async def test_the_frontends_origin_may_call_the_api(api: ModuleType) -> None:
    async with client(api.create_app()) as http:
        response = await http.options(
            "/api/v1/tools",
            headers={"Origin": FRONTEND_ORIGIN, "Access-Control-Request-Method": "POST"},
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == FRONTEND_ORIGIN


async def test_an_arbitrary_page_may_not(api: ModuleType) -> None:
    """The reason the origin list is not a wildcard.

    Phase 1 ships no authentication, so the browser refusing to send a cross-origin JSON
    POST without permission is the whole defence. ``allow_origins=["*"]`` grants that
    permission to every page the operator happens to visit, which can then register a tool
    pointing anywhere and start runs with it. The preflight has to be refused.
    """
    async with client(api.create_app()) as http:
        response = await http.options(
            "/api/v1/tools",
            headers={"Origin": HOSTILE_ORIGIN, "Access-Control-Request-Method": "POST"},
        )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


async def test_a_hostile_page_cannot_read_a_simple_request_either(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A GET needs no preflight, so it runs — and must come back unreadable.

    The distinction matters for what CORS actually protects: the request reached the
    handler, and what stops the page learning the answer is the missing header. The probes
    are stubbed because this is a test about the middleware, and waiting out two refused
    connections to say so would cost four seconds.
    """
    monkeypatch.setattr(api, "postgres_is_reachable", answers_yes)
    monkeypatch.setattr(api, "redis_is_reachable", answers_yes)

    async with client(api.create_app()) as http:
        response = await http.get("/health", headers={"Origin": HOSTILE_ORIGIN})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


async def test_no_credentials_are_accepted_from_the_browser(api: ModuleType) -> None:
    """There is nothing to send, and a wildcard alongside credentials is invalid anyway."""
    async with client(api.create_app()) as http:
        response = await http.options(
            "/api/v1/tools",
            headers={"Origin": FRONTEND_ORIGIN, "Access-Control-Request-Method": "POST"},
        )

    assert "access-control-allow-credentials" not in response.headers


async def test_the_allowed_origins_are_the_operators_to_set(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deployed instance is not on localhost, and the default must not be the only option."""
    monkeypatch.setenv("CORS_ORIGINS", "https://enxame.example, https://ops.enxame.example")
    get_settings.cache_clear()

    async with client(api.create_app()) as http:
        allowed = await http.options(
            "/api/v1/tools",
            headers={
                "Origin": "https://ops.enxame.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        default = await http.options(
            "/api/v1/tools",
            headers={"Origin": FRONTEND_ORIGIN, "Access-Control-Request-Method": "POST"},
        )

    assert allowed.headers["access-control-allow-origin"] == "https://ops.enxame.example"
    assert default.status_code == 400


async def test_health_reports_absent_dependencies_instead_of_failing(api: ModuleType) -> None:
    """The real thing, on a machine with neither Postgres nor Redis running.

    A health endpoint that answers 500 when a dependency is down says "the API is broken"
    for what is in fact "Redis is down" — the one distinction anybody reads it to make.
    """
    async with client(api.create_app()) as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json() == {"postgres": False, "redis": False}


async def test_health_survives_a_malformed_redis_url(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``RedisEventBus()`` raises on a URL ``redis.from_url`` cannot read.

    The draft built the bus above its ``try``, so a mistyped ``REDIS_URL`` — the most
    ordinary misconfiguration there is — made the health check itself the failure.
    """
    monkeypatch.setenv("REDIS_URL", "not-a-scheme://nowhere")
    get_settings.cache_clear()

    async with client(api.create_app()) as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json()["redis"] is False


async def test_health_survives_a_malformed_database_url(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``create_async_engine`` rejects a URL with no driver, and it is called per check."""
    monkeypatch.setenv("DATABASE_URL", "this is not a url")
    get_settings.cache_clear()

    async with client(api.create_app()) as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json()["postgres"] is False


async def test_health_reports_the_two_dependencies_separately(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One down and one up is the case the endpoint exists for; a single flag hides it."""
    monkeypatch.setattr(api, "get_engine", FakeEngine)

    async with client(api.create_app()) as http:
        response = await http.get("/health")

    assert response.json() == {"postgres": True, "redis": False}


async def test_the_postgres_check_runs_a_statement_rather_than_only_connecting(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``pool_pre_ping`` can still hand back a connection whose socket has gone."""
    engine = FakeEngine()
    monkeypatch.setattr(api, "get_engine", lambda: engine)

    assert await api.postgres_is_reachable() is True
    assert engine.statements == ["SELECT 1"]


async def test_the_redis_check_reports_what_the_bus_answered(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(api, "RedisEventBus", lambda: FakeBus(pong=True))

    assert await api.redis_is_reachable() is True


async def test_a_failed_redis_check_still_closes_its_client(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``/health`` is polled, so a client leaked per failure is a pool exhausted by it."""
    buses: list[FakeBus] = []

    def build() -> FakeBus:
        bus = FakeBus(error=OSError("connection refused"))
        buses.append(bus)
        return bus

    monkeypatch.setattr(api, "RedisEventBus", build)

    assert await api.redis_is_reachable() is False
    assert [bus.closed for bus in buses] == [True]
