"""Tests for the HTTP tool executor.

Nothing here touches the network. Requests are intercepted with ``respx``, and the
interception point is worth understanding: ``respx`` patches
``httpx.AsyncHTTPTransport.handle_async_request``, which :class:`PinnedTransport`
overrides and then calls via ``super()``. So the pinning rewrite still runs, and what
``respx`` records is the *pinned* request — URL host rewritten to the validated address,
``Host`` header still carrying the original hostname. Routes therefore match on the IP,
and every assertion about the outgoing request is an assertion about a request that went
through the real transport. Nothing is stubbed out to make the tests convenient, and the
executor's constructor signature is the production one.

DNS is faked through the ``resolver`` parameter the executor already accepts, so no test
performs a lookup. ``93.184.216.34`` stands in for a public address and ``10.0.0.5`` for
a private one; ``api.x.com`` never has to exist.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from enxame.adapters.http_tool import ExecutionResult, HttpToolExecutor
from enxame.domain.models import Tool, ToolKind
from enxame.domain.protocols import ToolContext

SCHEMA = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}

# One value for every call in this file, because none of them is about it: an HTTP call is
# the same call whichever run asked for it, and this executor accepts the context only so
# that the dispatcher can reach every kind through one signature.
CONTEXT = ToolContext(run_id="0192f0c0-0000-7000-8000-0000000000fc")

PUBLIC_IP = "93.184.216.34"
PRIVATE_IP = "10.0.0.5"
HOSTNAME = "api.x.com"

# The value the "secret outside the prefix" test proves a tool cannot reach.
MODEL_KEY = "sk-ant-must-never-leave-the-process"


@pytest.fixture(autouse=True)
def base_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The settings the executor reads at construction time.

    ``ANTHROPIC_API_KEY`` is set to a recognisable value on purpose: a test asserts it
    never reaches a request.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", MODEL_KEY)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.delenv("TOOL_SECRET_MISSING", raising=False)


def make_tool(**config_overrides: Any) -> Tool:
    config: dict[str, Any] = {"method": "GET", "url_template": f"https://{HOSTNAME}/o/{{id}}"}
    config.update(config_overrides)
    return Tool(
        id="0192f0c0-0000-7000-8000-000000000010",
        kind=ToolKind.HTTP,
        name="get_order",
        description="Order lookup",
        input_schema=SCHEMA,
        config=config,
    )


def public_resolver(host: str) -> list[str]:
    return [PUBLIC_IP]


def private_resolver(host: str) -> list[str]:
    return [PRIVATE_IP]


def executor(**kwargs: Any) -> HttpToolExecutor:
    kwargs.setdefault("resolver", public_resolver)
    return HttpToolExecutor(**kwargs)


# --- The eight core behaviours ----------------------------------------------------


async def test_successful_call_returns_the_body() -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="order-42"))

        result = await executor().execute(make_tool(), {"id": "42"}, CONTEXT)

    assert result == ExecutionResult(content="order-42", is_error=False, status_code=200)
    assert route.call_count == 1
    assert route.calls.last.request.url.path == "/o/42"


async def test_response_path_extracts_the_fragment() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(200, json={"data": {"items": [1, 2, 3]}}))

        result = await executor().execute(
            make_tool(response_path="data.items"), {"id": "42"}, CONTEXT
        )

    assert result.is_error is False
    assert json.loads(result.content) == [1, 2, 3]


async def test_server_error_becomes_an_error_result_not_an_exception() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(503, text="upstream down"))

        result = await executor().execute(make_tool(), {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert result.status_code == 503
    assert "503" in result.content
    assert "upstream down" in result.content


async def test_timeout_becomes_an_error_result() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(side_effect=httpx.ReadTimeout("read timed out"))

        result = await executor().execute(make_tool(), {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert result.status_code is None
    assert "timed out" in result.content


async def test_redirect_is_not_followed() -> None:
    """A 3xx is refused rather than chased: the policy approved one address, not two."""
    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(
            return_value=httpx.Response(302, headers={"Location": "http://169.254.169.254/"})
        )

        result = await executor().execute(make_tool(), {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert result.status_code == 302
    assert "Redirect not followed" in result.content
    assert route.call_count == 1  # exactly one request; the Location was never fetched


async def test_oversized_response_is_truncated() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(200, text="x" * 500))

        result = await executor(max_response_bytes=100).execute(make_tool(), {"id": "42"}, CONTEXT)

    assert result.is_error is False
    assert result.content.startswith("x" * 100)
    assert "x" * 101 not in result.content
    assert "truncated" in result.content


# --- The size limit binds at ingestion, not at the end ----------------------------


class CountingBody:
    """An async byte stream that records how many chunks were pulled out of it.

    The count is the whole point: it distinguishes "the executor read everything and
    then trimmed" from "the executor stopped reading", which is the difference between
    a limit that protects the model's context window and one that also protects this
    process.
    """

    def __init__(self, chunk: bytes, count: int) -> None:
        self._chunk = chunk
        self._count = count
        self.emitted = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(self._count):
            self.emitted += 1
            yield self._chunk


async def test_reading_stops_once_the_limit_is_crossed() -> None:
    """A body far larger than the limit is never fully pulled off the socket.

    One megabyte is offered in one-kilobyte chunks against a 2.5 KB limit. A reader
    that buffered first would drain all 1000 chunks and only then trim; this one is
    expected to stop at 3 — the first chunk that crosses the limit, and no more.
    """
    body = CountingBody(b"x" * 1000, 1000)

    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(200, content=body))

        result = await executor(max_response_bytes=2500).execute(make_tool(), {"id": "42"}, CONTEXT)

    assert body.emitted == 3
    assert result.is_error is False
    assert result.content.startswith("x" * 2500)
    assert "truncated" in result.content


async def test_a_redirect_is_refused_without_reading_its_body() -> None:
    """The status is read from the headers, so the body never starts arriving."""
    body = CountingBody(b"x" * 1000, 1000)

    with respx.mock(assert_all_called=False) as router:
        router.route().mock(
            return_value=httpx.Response(
                302, headers={"Location": "http://169.254.169.254/"}, content=body
            )
        )

        result = await executor().execute(make_tool(), {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert result.status_code == 302
    assert body.emitted == 0


# --- The global timeout is a ceiling ----------------------------------------------


def effective_timeout(route: respx.Route) -> float:
    """The timeout httpx recorded on the request it actually sent.

    ``httpx`` stores the resolved timeout in the request extensions, which makes the
    clamp observable at the point where it matters rather than by reading the
    executor's own attributes back.
    """
    values = set(route.calls.last.request.extensions["timeout"].values())
    assert len(values) == 1, f"expected one timeout across all phases, got {values}"
    return values.pop()


async def test_a_tool_cannot_ask_for_more_time_than_the_ceiling() -> None:
    """Registering `timeout_seconds: 3600` must not hold a worker for an hour."""
    tool = make_tool(timeout_seconds=3600)

    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="ok"))

        result = await executor(max_timeout=30).execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is False
    assert effective_timeout(route) == 30


async def test_a_tool_may_ask_for_less_than_the_ceiling() -> None:
    """The ceiling caps; it does not overwrite. Tightening stays the tool's choice."""
    tool = make_tool(timeout_seconds=5)

    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="ok"))

        result = await executor(max_timeout=30).execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is False
    assert effective_timeout(route) == 5


async def test_the_ceiling_comes_from_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without an explicit override the ceiling is TOOL_TIMEOUT, not a hardcoded value."""
    monkeypatch.setenv("TOOL_TIMEOUT", "7")
    tool = make_tool(timeout_seconds=3600)

    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="ok"))

        result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is False
    assert effective_timeout(route) == 7


async def test_private_address_is_blocked_before_any_request() -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.route()

        result = await HttpToolExecutor(resolver=private_resolver).execute(
            make_tool(), {"id": "42"}, CONTEXT
        )

    assert result.is_error is True
    assert result.status_code is None
    assert "Blocked address" in result.content
    assert PRIVATE_IP in result.content
    assert route.call_count == 0  # nothing was sent


async def test_missing_placeholder_becomes_an_error_result() -> None:
    with respx.mock(assert_all_called=False) as router:
        route = router.route()

        result = await executor().execute(make_tool(), {"wrong_key": "42"}, CONTEXT)

    assert result.is_error is True
    assert "Input error" in result.content
    assert "id" in result.content
    assert route.call_count == 0


# --- The connection goes to the validated address ---------------------------------


async def test_request_is_sent_to_the_validated_address_keeping_the_hostname() -> None:
    """The pinning survives the trip through the executor.

    ``respx`` sits behind :class:`PinnedTransport`, so the recorded request is the one
    the transport produced: host rewritten to the address ``net_guard`` approved, ``Host``
    header still naming the virtual host the certificate would be checked against.
    """
    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="ok"))

        await executor().execute(make_tool(), {"id": "42"}, CONTEXT)

    request = route.calls.last.request
    assert request.url.host == PUBLIC_IP
    assert request.headers["host"] == HOSTNAME


async def test_the_hostname_is_resolved_exactly_once() -> None:
    """Resolution happens in ``net_guard`` and nowhere else.

    The transport is handed an address, not a name, so there is no second lookup for a
    rebinding attack to land between. A resolver called twice would mean the guard's
    verdict and the connection could disagree.
    """
    calls: list[str] = []

    def counting_resolver(host: str) -> list[str]:
        calls.append(host)
        return [PUBLIC_IP]

    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="ok"))

        result = await HttpToolExecutor(resolver=counting_resolver).execute(
            make_tool(), {"id": "42"}, CONTEXT
        )

    assert result.is_error is False
    assert calls == [HOSTNAME]
    assert route.calls.last.request.url.host == PUBLIC_IP


# --- Authentication ---------------------------------------------------------------


async def test_bearer_secret_reaches_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOL_SECRET_X", "s3cr3t-token")
    tool = make_tool(auth={"type": "bearer", "secret_env": "TOOL_SECRET_X"})

    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="ok"))

        result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is False
    assert route.calls.last.request.headers["authorization"] == "Bearer s3cr3t-token"


async def test_header_secret_reaches_the_named_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOL_SECRET_X", "s3cr3t-token")
    tool = make_tool(auth={"type": "header", "secret_env": "TOOL_SECRET_X", "param": "X-Api-Key"})

    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="ok"))

        result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is False
    assert route.calls.last.request.headers["x-api-key"] == "s3cr3t-token"


async def test_query_secret_reaches_the_query_string(monkeypatch: pytest.MonkeyPatch) -> None:
    """And the template's own query survives being merged with it."""
    monkeypatch.setenv("TOOL_SECRET_X", "s3cr3t token")
    tool = make_tool(
        url_template=f"https://{HOSTNAME}/o/{{id}}?verbose=1",
        auth={"type": "query", "secret_env": "TOOL_SECRET_X", "param": "api_key"},
    )

    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(200, text="ok"))

        result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is False
    request = route.calls.last.request
    assert request.url.params["api_key"] == "s3cr3t token"
    assert request.url.params["verbose"] == "1"


async def test_missing_secret_becomes_an_error_result() -> None:
    tool = make_tool(auth={"type": "bearer", "secret_env": "TOOL_SECRET_MISSING"})

    with respx.mock(assert_all_called=False) as router:
        route = router.route()

        result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert "Authentication error" in result.content
    assert "TOOL_SECRET_MISSING" in result.content
    assert route.call_count == 0


async def test_a_tool_cannot_read_a_secret_outside_the_tool_namespace() -> None:
    """A registered tool cannot exfiltrate the model provider's API key.

    ``ANTHROPIC_API_KEY`` is set in this process and the tool asks for it by name. The
    prefix check in ``Settings.tool_secret`` is the only thing standing between a tool
    author and that value, so this asserts three separate things: the call fails, no
    request leaves, and the key appears nowhere in what the agent gets to read.
    """
    tool = make_tool(auth={"type": "bearer", "secret_env": "ANTHROPIC_API_KEY"})

    with respx.mock(assert_all_called=False) as router:
        route = router.route()

        result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert "TOOL_SECRET_" in result.content
    assert route.call_count == 0
    assert MODEL_KEY not in result.content


# --- Header injection -------------------------------------------------------------


async def test_crlf_from_the_payload_becomes_an_error_result() -> None:
    """A value that would forge a second header stops the call.

    The payload is written by the model from data it may not control, so this is the
    boundary where a header-splitting attempt has to die.
    """
    tool = make_tool(headers={"X-Trace": "{trace}"})

    with respx.mock(assert_all_called=False) as router:
        route = router.route()

        result = await executor().execute(
            tool, {"id": "42", "trace": "abc\r\nX-Admin: true"}, CONTEXT
        )

    assert result.is_error is True
    assert "Invalid header" in result.content
    assert route.call_count == 0


# --- response_path edge cases -----------------------------------------------------


async def test_response_path_without_a_match_returns_null() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(200, json={"data": {}}))

        result = await executor().execute(
            make_tool(response_path="data.absent"), {"id": "42"}, CONTEXT
        )

    assert result.is_error is False
    assert result.content == "null"


async def test_non_json_response_with_a_response_path_falls_back_to_the_body() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(200, text="plain text, not json"))

        result = await executor().execute(
            make_tool(response_path="data.items"), {"id": "42"}, CONTEXT
        )

    assert result.is_error is False
    assert result.content == "plain text, not json"


async def test_unparseable_response_path_falls_back_to_the_body() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(return_value=httpx.Response(200, json={"data": 1}))

        result = await executor().execute(make_tool(response_path="data["), {"id": "42"}, CONTEXT)

    assert result.is_error is False
    assert json.loads(result.content) == {"data": 1}


# --- Bodies -----------------------------------------------------------------------


async def test_post_body_template_reaches_the_server() -> None:
    tool = make_tool(
        method="POST",
        url_template=f"https://{HOSTNAME}/orders",
        body_template={"order": "{id}", "meta": {"source": "enxame"}, "retries": 2},
    )

    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=httpx.Response(201, text="created"))

        result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is False
    assert result.status_code == 201
    request = route.calls.last.request
    assert request.method == "POST"
    assert json.loads(request.content) == {
        "order": "42",
        "meta": {"source": "enxame"},
        "retries": 2,
    }


# --- Nothing escapes --------------------------------------------------------------


async def test_connection_failure_becomes_an_error_result() -> None:
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(side_effect=httpx.ConnectError("connection refused"))

        result = await executor().execute(make_tool(), {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert "Network failure" in result.content


async def test_an_unexpected_transport_error_still_becomes_a_result() -> None:
    """The invariant holds for failures nobody enumerated.

    ``httpx.HTTPError`` does not cover everything that can come out of a transport —
    ``httpx.InvalidURL`` and plain programming errors are not part of that hierarchy —
    and an agent run must survive them too.
    """
    with respx.mock(assert_all_called=False) as router:
        router.route().mock(side_effect=RuntimeError("something nobody predicted"))

        result = await executor().execute(make_tool(), {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert "something nobody predicted" in result.content


async def test_a_tool_of_another_kind_becomes_an_error_result() -> None:
    tool = make_tool()
    # Bypasses validation on purpose: a stored row could carry a kind this executor does
    # not handle, and that must not raise.
    object.__setattr__(tool, "kind", ToolKind.TRANSFORM)

    result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert "not http" in result.content


async def test_a_config_that_is_not_a_valid_http_tool_becomes_an_error_result() -> None:
    tool = make_tool()
    tool.config["method"] = "TRACE"

    result = await executor().execute(tool, {"id": "42"}, CONTEXT)

    assert result.is_error is True
    assert "Invalid configuration" in result.content
