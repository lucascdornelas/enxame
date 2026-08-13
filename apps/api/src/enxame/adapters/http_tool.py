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
from enxame.domain.protocols import ToolContext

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

    Both limits below are enforced against the tool, not merely advertised to it. The
    URL is registered by a user rather than chosen and audited by the team, so a
    careless entry pointing at a dump endpoint is an ordinary mistake — and it must
    cost this worker a bounded amount of memory and a bounded amount of time, not an
    unbounded amount of either.
    """

    def __init__(
        self,
        *,
        resolver: Callable[[str], list[str]] | None = None,
        max_response_bytes: int | None = None,
        max_timeout: float | None = None,
        allow_private: bool | None = None,
    ) -> None:
        settings = get_settings()
        self._resolver = resolver
        self._max_bytes = max_response_bytes or settings.tool_max_response_bytes
        self._max_timeout = max_timeout or settings.tool_timeout
        self._allow_private = (
            settings.tool_allow_private_ips if allow_private is None else allow_private
        )

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        """Call ``tool`` with ``payload`` and return the outcome, never raising.

        ``context`` is accepted and ignored. An HTTP call is the same call whichever run
        asked for it, and the parameter is here because the dispatcher reaches every kind
        through one signature — dropping it from this executor alone would make the
        protocol something each implementation negotiates separately.
        """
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

        # The global setting is a ceiling, not a default: a tool registered with
        # `timeout_seconds: 3600` would otherwise hold a worker for an hour. A tool
        # asking for less than the ceiling still gets less — tightening is always allowed.
        timeout = min(config.timeout_seconds, self._max_timeout)

        try:
            # Streamed rather than read whole: the size limit has to apply while the body
            # is arriving. Buffering first and trimming afterwards would protect the
            # model's context window but not this process, and the body's size is chosen
            # by whatever the registered URL happens to point at.
            async with (
                httpx.AsyncClient(
                    transport=PinnedTransport(validated_ip),
                    follow_redirects=False,
                    timeout=timeout,
                ) as client,
                client.stream(config.method, target, headers=headers, json=body) as response,
            ):
                if 300 <= response.status_code < 400:
                    # Headers arrive before the body, so the redirect is refused without
                    # reading a single byte of it. The policy approved this address; the
                    # Location target has been through no such check.
                    return ExecutionResult(
                        content=(
                            "Redirect not followed by security policy "
                            f"(status {response.status_code})."
                        ),
                        is_error=True,
                        status_code=response.status_code,
                    )
                raw_bytes, truncated = await self._read_capped(response)
        except httpx.TimeoutException as exc:
            return ExecutionResult(content=f"Tool call timed out: {exc}", is_error=True)
        except httpx.HTTPError as exc:
            return ExecutionResult(content=f"Network failure: {exc}", is_error=True)

        return self._build_result(response, config, raw_bytes, truncated)

    async def _read_capped(self, response: httpx.Response) -> tuple[bytes, bool]:
        """Read the body until the limit is crossed, then stop pulling from the socket.

        Returning from inside the loop abandons the iterator, and the enclosing stream
        context closes the response — so a body far larger than the limit costs one
        chunk more than the limit, not its full size.
        """
        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes():
            chunks.append(chunk)
            total += len(chunk)
            if total > self._max_bytes:
                return b"".join(chunks)[: self._max_bytes], True
        return b"".join(chunks), False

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

    def _build_result(
        self,
        response: httpx.Response,
        config: HttpToolConfig,
        raw_bytes: bytes,
        truncated: bool,
    ) -> ExecutionResult:
        # The cut lands wherever the limit fell, which may be mid-character, so the
        # decode has to tolerate a broken tail.
        raw = raw_bytes.decode(response.encoding or "utf-8", errors="ignore")

        if response.status_code >= 400:
            content, cut = self._cap_text(f"The tool responded {response.status_code}: {raw}")
            return ExecutionResult(
                content=self._note_truncation(content, truncated or cut),
                is_error=True,
                status_code=response.status_code,
            )

        content, cut = self._cap_text(self._extract(raw, config))
        return ExecutionResult(
            content=self._note_truncation(content, truncated or cut),
            is_error=False,
            status_code=response.status_code,
        )

    def _cap_text(self, content: str) -> tuple[str, bool]:
        """Second cap, on the text the agent will actually read.

        Ingestion already bounded the body, so this rarely fires; it is here because
        extraction is not guaranteed to shrink what it was given — ``json.dumps``
        escaping can make the rendered fragment longer than the bytes it came from.
        """
        encoded = content.encode()
        if len(encoded) <= self._max_bytes:
            return content, False
        return encoded[: self._max_bytes].decode(errors="ignore"), True

    @staticmethod
    def _note_truncation(content: str, truncated: bool) -> str:
        """Say so when something was dropped, once, whichever cap did the dropping.

        Silence would leave the agent treating a fragment as the whole answer.
        """
        return content + TRUNCATION_NOTICE if truncated else content

    def _extract(self, raw: str, config: HttpToolConfig) -> str:
        """Narrow the body down to ``response_path``, falling back to the whole body.

        A response that is not JSON, or an expression that does not parse, is a
        configuration problem the agent cannot fix mid-run; handing it the raw body is
        more useful than handing it an error, since the answer it needs is often in
        there anyway. A truncated body lands here too: its JSON no longer parses, so the
        agent gets the fragment rather than nothing.
        """
        if not config.response_path:
            return raw
        try:
            extracted = jmespath.search(config.response_path, json.loads(raw))
        except ValueError:
            # Covers both a body that is not JSON (`json.JSONDecodeError`) and an
            # unparseable expression (`jmespath.exceptions.JMESPathError`).
            return raw
        return json.dumps(extracted, ensure_ascii=False)
