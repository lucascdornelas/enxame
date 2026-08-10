from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
import jmespath

from enxame.adapters.net_guard import BlockedAddressError, resolve_and_validate
from enxame.adapters.pinned_transport import PinnedTransport
from enxame.adapters.templating import (
    InvalidHeaderValueError,
    MissingPlaceholderError,
    render_header_value,
    render_json,
    render_url,
)
from enxame.config import get_settings
from enxame.domain.models import AuthType, HttpToolConfig, Tool, ToolKind

TRUNCATION_NOTICE = "\n\n[response truncated for exceeding the size limit]"


@dataclass(slots=True)
class ExecutionResult:
    """What the agent gets back from a tool call.

    ``is_error`` is the whole point: a failed call is still a result, and the agent
    reads ``content`` to decide whether to retry, try another tool, or report to the
    user. ``status_code`` is ``None`` when the failure happened before any response
    arrived — a blocked address or an unrenderable template, for instance.
    """

    content: str
    is_error: bool
    status_code: int | None = None


class HttpToolExecutor:
    """Executes tools of kind `http`.

    Three pieces are composed here rather than reimplemented: ``net_guard`` decides
    which address may be reached, ``PinnedTransport`` makes the connection go to that
    exact address, and ``templating`` renders the agent's arguments into the URL,
    headers and body. This class is only the order in which they run — and that order
    matters: the address is validated *before* a socket is opened, and every value the
    agent supplied is rendered by a function that knows how to neutralise it.

    Never raises. Every failure — a bad template, a refused address, a timeout, an
    oversized body, a third-party API that is simply down — becomes an error-marked
    result. An agent run must not be torn down because someone else's API returned
    500; the model is perfectly capable of reading "the tool responded 500" and
    deciding what to do next. The last-resort ``except Exception`` below exists to
    keep that promise for failure modes nobody enumerated; ``BaseException``
    (cancellation, in particular) is deliberately left to propagate.
    """

    def __init__(
        self,
        *,
        resolver: Callable[[str], list[str]] | None = None,
        max_response_bytes: int | None = None,
        allow_private: bool | None = None,
    ) -> None:
        settings = get_settings()
        self._resolver = resolver
        self._max_bytes = max_response_bytes or settings.tool_max_response_bytes
        self._allow_private = (
            settings.tool_allow_private_ips if allow_private is None else allow_private
        )

    async def execute(self, tool: Tool, payload: dict[str, Any]) -> ExecutionResult:
        """Call ``tool`` with ``payload`` and return the outcome, never raising."""
        try:
            return await self._execute(tool, payload)
        except Exception as exc:  # noqa: BLE001 - the invariant is the reason this exists
            return ExecutionResult(content=f"Tool call failed: {exc!r}", is_error=True)

    async def _execute(self, tool: Tool, payload: dict[str, Any]) -> ExecutionResult:
        if tool.kind is not ToolKind.HTTP:
            return ExecutionResult(
                content=f"Invalid configuration: tool kind {tool.kind} is not http", is_error=True
            )

        try:
            config = HttpToolConfig.model_validate(tool.config)
            url = render_url(config.url_template, payload)
            headers = {k: render_header_value(v, payload) for k, v in config.headers.items()}
            body = render_json(config.body_template, payload) if config.body_template else None
        except MissingPlaceholderError as exc:
            return ExecutionResult(content=f"Input error: {exc}", is_error=True)
        except InvalidHeaderValueError as exc:
            return ExecutionResult(content=f"Invalid header: {exc}", is_error=True)
        except ValueError as exc:
            return ExecutionResult(content=f"Invalid configuration: {exc}", is_error=True)

        params: dict[str, str] = {}
        try:
            self._apply_auth(config, headers, params)
        except ValueError as exc:
            # Includes the tool trying to read a variable outside the TOOL_SECRET_
            # namespace, which `Settings.tool_secret` refuses.
            return ExecutionResult(content=f"Authentication error: {exc}", is_error=True)

        host = urlparse(url).hostname or ""
        try:
            validated_ip = resolve_and_validate(
                host, resolver=self._resolver, allow_private=self._allow_private
            )
        except BlockedAddressError as exc:
            return ExecutionResult(content=f"Blocked address: {exc}", is_error=True)

        # Merging keeps any query string the template already carried; handing `params`
        # to httpx would replace the query wholesale and silently drop it.
        target = httpx.URL(url)
        if params:
            target = target.copy_merge_params(params)

        try:
            async with httpx.AsyncClient(
                transport=PinnedTransport(validated_ip),
                follow_redirects=False,
                timeout=config.timeout_seconds,
            ) as client:
                response = await client.request(config.method, target, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            return ExecutionResult(content=f"Tool call timed out: {exc}", is_error=True)
        except httpx.HTTPError as exc:
            return ExecutionResult(content=f"Network failure: {exc}", is_error=True)

        return self._build_result(response, config)

    def _apply_auth(
        self, config: HttpToolConfig, headers: dict[str, str], params: dict[str, str]
    ) -> None:
        """Place the credential where the tool declared it belongs.

        The secret is read here and nowhere else, and only through
        ``Settings.tool_secret``, whose ``TOOL_SECRET_`` prefix check is what stops a
        registered tool from naming ``ANTHROPIC_API_KEY`` and shipping it to its own
        server. Auth is applied last so it wins over a header of the same name coming
        from the tool's own configuration.

        Raises:
            ValueError: when the referenced environment variable is unset, empty, or
                outside the tool-secret namespace.
        """
        auth = config.auth
        if auth.type is AuthType.NONE:
            return
        secret = get_settings().tool_secret(auth.secret_env or "")
        if auth.type is AuthType.BEARER:
            headers["Authorization"] = f"Bearer {secret}"
        elif auth.type is AuthType.HEADER:
            headers[auth.param or ""] = secret
        elif auth.type is AuthType.QUERY:
            params[auth.param or ""] = secret

    def _build_result(self, response: httpx.Response, config: HttpToolConfig) -> ExecutionResult:
        if 300 <= response.status_code < 400:
            # The client does not follow redirects, because the address the policy
            # approved was the one in the original URL. Reporting the refusal is more
            # useful to the agent than an opaque empty body.
            return ExecutionResult(
                content=(
                    f"Redirect not followed by security policy (status {response.status_code})."
                ),
                is_error=True,
                status_code=response.status_code,
            )

        raw = response.text
        if response.status_code >= 400:
            return ExecutionResult(
                content=self._truncate(f"The tool responded {response.status_code}: {raw}"),
                is_error=True,
                status_code=response.status_code,
            )

        return ExecutionResult(
            content=self._truncate(self._extract(raw, response, config)),
            is_error=False,
            status_code=response.status_code,
        )

    def _truncate(self, content: str) -> str:
        """Cap what reaches the agent, measured after extraction.

        The limit protects the model's context window, so it applies to the text the
        agent will actually read — not to the body it was derived from.
        """
        encoded = content.encode()
        if len(encoded) <= self._max_bytes:
            return content
        return encoded[: self._max_bytes].decode(errors="ignore") + TRUNCATION_NOTICE

    def _extract(self, raw: str, response: httpx.Response, config: HttpToolConfig) -> str:
        """Narrow the body down to ``response_path``, falling back to the whole body.

        A response that is not JSON, or an expression that does not parse, is a
        configuration problem the agent cannot fix mid-run; handing it the raw body is
        more useful than handing it an error, since the answer it needs is often in
        there anyway.
        """
        if not config.response_path:
            return raw
        try:
            extracted = jmespath.search(config.response_path, response.json())
        except ValueError:
            # Covers both a body that is not JSON (`json.JSONDecodeError`) and an
            # unparseable expression (`jmespath.exceptions.JMESPathError`).
            return raw
        return json.dumps(extracted, ensure_ascii=False)
