"""Client and executor for Model Context Protocol (MCP) servers."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from enxame.adapters.http_tool import ExecutionResult
from enxame.adapters.net_guard import BlockedAddressError, resolve_and_validate
from enxame.adapters.pinned_transport import PinnedTransport
from enxame.config import get_settings
from enxame.domain.models import McpToolConfig, Tool
from enxame.domain.protocols import ToolContext


class McpClient:
    """Lightweight async MCP client over SSE / HTTP POST transport."""

    def __init__(
        self,
        server_url: str,
        auth_header: str | None = None,
        timeout_seconds: int = 30,
        resolver: Callable[[str], list[str]] | None = None,
        allow_private: bool | None = None,
    ) -> None:
        self.server_url = server_url
        self.auth_header = auth_header
        self.timeout = timeout_seconds
        self._resolver = resolver
        if allow_private is None:
            try:
                self._allow_private = get_settings().tool_allow_private_ips
            except Exception:  # noqa: BLE001
                self._allow_private = False
        else:
            self._allow_private = allow_private

    def _get_headers(self) -> dict[str, str]:
        headers = {"Accept": "text/event-stream, application/json"}
        if self.auth_header:
            headers["Authorization"] = self.auth_header
        return headers

    async def _resolve_client(self) -> tuple[httpx.AsyncClient, str]:
        parsed = urlparse(self.server_url)
        host = parsed.hostname or ""
        ip = resolve_and_validate(host, resolver=self._resolver, allow_private=self._allow_private)
        transport = PinnedTransport(pinned_ip=ip)
        client = httpx.AsyncClient(
            transport=transport,
            timeout=self.timeout,
            headers=self._get_headers(),
        )
        return client, host

    async def _get_endpoint(self, client: httpx.AsyncClient) -> str:
        """Establish SSE connection to read the endpoint event without blocking."""
        endpoint = None
        try:
            async with client.stream("GET", self.server_url) as response:
                async for line in response.aiter_lines():
                    if line.startswith("event: endpoint"):
                        continue
                    if line.startswith("data:"):
                        data_part = line.replace("data:", "").strip()
                        if "/messages" in data_part or data_part.startswith("/"):
                            endpoint = data_part
                            break
        except Exception:  # noqa: BLE001
            endpoint = None

        if not endpoint:
            endpoint = "/messages"

        # Safe join ensuring the post endpoint does not change to another untrusted host
        full_url = urljoin(self.server_url, endpoint)
        parsed_server = urlparse(self.server_url)
        parsed_target = urlparse(full_url)
        if parsed_target.netloc != parsed_server.netloc:
            raise BlockedAddressError(
                f"Cross-host redirection in MCP endpoint forbidden: {full_url}"
            )
        return full_url

    async def list_tools(self) -> list[dict[str, Any]]:
        client, host = await self._resolve_client()
        try:
            post_url = await self._get_endpoint(client)
            req_body = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/list",
                "params": {},
            }
            res = await client.post(post_url, json=req_body, headers={"Host": host})
            data = res.json()
            if "error" in data:
                raise RuntimeError(f"MCP tools/list error: {data['error']}")
            return data.get("result", {}).get("tools", [])
        finally:
            await client.aclose()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        client, host = await self._resolve_client()
        try:
            post_url = await self._get_endpoint(client)
            req_body = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": name,
                    "arguments": arguments,
                },
            }
            res = await client.post(post_url, json=req_body, headers={"Host": host})
            data = res.json()
            if "error" in data:
                return {
                    "isError": True,
                    "content": [
                        {"type": "text", "text": data["error"].get("message", str(data["error"]))}
                    ],
                }
            return data.get("result", {})
        finally:
            await client.aclose()


def mcp_schema_to_input_schema(mcp_tool: dict[str, Any]) -> dict[str, Any]:
    """Convert an MCP tool definition into Enxame's tool input_schema format."""
    schema = mcp_tool.get("inputSchema", {})
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return {"type": "object", "properties": {}}
    return schema


class McpToolExecutor:
    """Executes tools of kind `mcp`."""

    def __init__(
        self,
        *,
        resolver: Callable[[str], list[str]] | None = None,
        allow_private: bool | None = None,
    ) -> None:
        self._resolver = resolver
        self._allow_private = allow_private

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        config: McpToolConfig = tool.parsed_config()  # type: ignore[assignment]
        if config.enabled_tools and config.tool_name not in config.enabled_tools:
            return ExecutionResult(
                content=f"Tool '{config.tool_name}' is not in the enabled_tools list of this MCP server.",
                is_error=True,
            )
        client = McpClient(
            server_url=config.server_url,
            auth_header=config.auth_header,
            timeout_seconds=config.timeout_seconds,
            resolver=self._resolver,
            allow_private=self._allow_private,
        )
        try:
            raw_result = await client.call_tool(config.tool_name, payload)
            is_error = raw_result.get("isError", False)
            content_parts = raw_result.get("content", [])
            texts = [part.get("text", "") for part in content_parts if isinstance(part, dict)]
            content = "\n".join(texts) if texts else json.dumps(raw_result, ensure_ascii=False)
            return ExecutionResult(content=content, is_error=is_error, status_code=200)
        except BlockedAddressError as exc:
            return ExecutionResult(content=f"Address blocked: {exc}", is_error=True)
        except Exception as exc:  # noqa: BLE001
            return ExecutionResult(content=f"MCP call failed: {exc}", is_error=True)
