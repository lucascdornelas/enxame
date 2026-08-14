"""Executes tools of kind `transform`: a JMESPath expression over data the model never reads.

The point is the data that does *not* move. A naive transform — the agent restating the
rows in its own tool call — saves nothing, because the volume crosses the context twice.
Every tool result is already stored in ``run_steps.payload``, so the agent cites the
*ordinal* of the step to transform and the bytes are read here, from the database. What
returns is the small result. It is the same idea as programmatic tool calling: computation
over data the model does not have to look at.

**Safety comes from the language, not from isolation.** JMESPath is not Turing-complete,
performs no I/O and imports nothing, so there is no escape surface to sandbox (§7.3.3).
What remains is resource use and scope, and both are handled explicitly below.

**The evaluation timeout is softer than it sounds, and this is the honest statement of
it.** ``asyncio.wait_for`` frees *this coroutine* after the deadline; the thread running
the expression keeps going until the expression finishes, because synchronous Python
cannot be interrupted without killing the process. A worker has a bounded thread pool, so
enough pathological expressions would exhaust it. The defence that actually bounds the
work is the input ceiling — a filter is expensive because the collection is large, so
refusing a large collection before evaluating costs nothing and prevents the case the
timeout only reports.

Never raises, like every executor: the dispatcher's contract is that failure comes back as
an error-marked result the agent can read and act on (invariant I1).
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Protocol

import jmespath
from pydantic import ValidationError

from enxame.adapters.http_tool import ExecutionResult
from enxame.config import get_settings
from enxame.domain.models import Tool, ToolKind, TransformToolConfig
from enxame.domain.protocols import ToolContext

TRUNCATION_NOTICE = "\n\n[output truncated for exceeding the size limit]"


class StepReader(Protocol):
    """Reading one stored step, named here because this is the only thing that needs it.

    Same shape as ``services.run_executor.RunStore``: a port declared where it is
    consumed, satisfied structurally by an implementation that never imports it.

    ``run_id`` is a parameter rather than something the implementation remembers, and the
    query is expected to filter on **both** it and the ordinal. Reading by ordinal and
    checking the run afterwards would be the same guarantee written in the weaker place.
    """

    async def payload_at(self, run_id: str, ordinal: int) -> dict[str, Any] | None: ...


class TransformExecutor:
    """Evaluates a tool's fixed expression against data named by the call."""

    def __init__(
        self,
        *,
        steps: StepReader,
        timeout_seconds: float | None = None,
        max_input_bytes: int | None = None,
    ) -> None:
        settings = get_settings()
        self._steps = steps
        self._timeout = timeout_seconds or settings.transform_timeout_seconds
        self._max_input_bytes = max_input_bytes or settings.transform_max_input_bytes

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        try:
            return await self._execute(tool, payload, context)
        except Exception as exc:  # noqa: BLE001 - the invariant is the reason this exists
            return ExecutionResult(content=f"Tool call failed: {exc!r}", is_error=True)

    async def _execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        if tool.kind is not ToolKind.TRANSFORM:
            return _error(f"Invalid configuration: tool kind {tool.kind} is not transform")

        try:
            config = TransformToolConfig.model_validate(tool.config)
        except ValidationError as exc:
            return _error(f"Invalid configuration: {exc}")

        resolved = await self._resolve_origin(payload, context)
        if isinstance(resolved, ExecutionResult):
            return resolved

        document = {"data": resolved}
        encoded = json.dumps(document, ensure_ascii=False, default=str).encode()
        if len(encoded) > self._max_input_bytes:
            # Refused before evaluating, which is the whole value of this check: an
            # expression that has not started has cost nothing.
            return _error(
                f"The data to transform is too large: {len(encoded)} bytes against a "
                f"limit of {self._max_input_bytes}. Narrow it before transforming, or "
                f"use the tool that produced it to return less."
            )

        try:
            # Compiled inside the thread rather than once per tool, so that compilation
            # counts against the same deadline as evaluation — a pathological *expression*
            # is as much a way to spend a second as a pathological input.
            result = await asyncio.wait_for(
                asyncio.to_thread(_search, config.expression, document), self._timeout
            )
        except TimeoutError:
            return _error(
                f"The expression took too long to evaluate (over {self._timeout}s) and "
                f"was abandoned."
            )
        except Exception as exc:  # noqa: BLE001 - a valid expression can still fail here
            # Registration proved the expression parses; meeting data it cannot handle is
            # a different failure and belongs to the call, not to the tool.
            return _error(f"The expression failed on this data: {exc}")

        return _capped(json.dumps(result, ensure_ascii=False, default=str), config.max_output_bytes)

    async def _resolve_origin(
        self, payload: dict[str, Any], context: ToolContext
    ) -> Any | ExecutionResult:
        """Answer what to transform, or the refusal explaining why nothing was resolved.

        The two arguments are exclusive and one is required. Preferring one silently would
        make the behaviour depend on a precedence rule nobody wrote down, and the model
        would have no way to see that its other argument was ignored.
        """
        has_step = payload.get("source_step") is not None
        has_data = "data" in payload

        if has_step and has_data:
            return _error(
                "Give either 'source_step' or 'data', not both: they name two different "
                "sources and only one can be transformed."
            )
        if not has_step and not has_data:
            return _error(
                "Nothing to transform. Give 'source_step' with the ordinal of an earlier "
                "step in this run, or 'data' with the values inline."
            )
        if has_data:
            return payload["data"]

        ordinal = int(payload["source_step"])
        if context.run_id is None:
            return _error(
                "'source_step' can only be used inside a run, and this call is not part "
                "of one. Pass the values inline as 'data' instead."
            )

        stored = await self._steps.payload_at(context.run_id, ordinal)
        if stored is None:
            return _error(
                f"No step {ordinal} in this run. Check the ordinal against the steps "
                f"already taken, or pass the values inline as 'data'."
            )
        return _origin_from(stored, ordinal)


def _origin_from(stored: dict[str, Any], ordinal: int) -> Any | ExecutionResult:
    """The transformable part of a stored step.

    A ``tool_result`` step stores the answer as a JSON *string* under ``content``, wrapped
    alongside bookkeeping the expression has no use for. Handing the wrapper over would
    force every expression to be written as ``data.content`` and then meet a string that
    JMESPath cannot look inside — which would make the whole kind useless for its main
    case, transforming what an HTTP tool returned. So the content is unwrapped and parsed.

    A step whose call failed is refused rather than unwrapped. Its content is an error
    message, and an aggregation over an error message yields ``null`` — which the model
    reads as "there were none". A wrong answer that looks like a right one is the worst
    thing this tool could return, so the failure is named instead.
    """
    if "tool_name" in stored and "content" not in stored:
        # A tool *call*, not its result — and this is the mistake a model actually makes,
        # observed three times in one run during the phase 3 verification. A call and its
        # result are two steps and the call comes first, so "the step where I fetched the
        # forecast" is naturally read as the call's ordinal.
        #
        # Handed over as data, the call's own bookkeeping reaches the expression and the
        # failure surfaces as a JMESPath type error about ``None`` — which says nothing about
        # having pointed one step too early. The model's recovery from that was to re-fetch
        # and try the next ordinal, paying for the HTTP call again each time. Naming the
        # result's ordinal turns that into one correction.
        return _error(
            f"Step {ordinal} is the *call* to {stored['tool_name']}, not its result. "
            f"A call and its result are two steps: try {ordinal + 1}."
        )

    if "content" not in stored:
        # Not a tool result — a retrieval, a note. The payload is already structured data
        # and is handed over as it stands.
        return stored

    if stored.get("is_error"):
        return _error(
            f"Step {ordinal} is a failed tool call, so it has no result to transform. "
            f"Its content is an error message."
        )

    content = stored["content"]
    try:
        return json.loads(content)
    except (TypeError, ValueError):
        # Plain text is legitimate output — an expression over it can still be written,
        # and refusing would be this layer deciding what a tool is allowed to return.
        return content


def _search(expression: str, document: dict[str, Any]) -> Any:
    return jmespath.compile(expression).search(document)


def _error(message: str) -> ExecutionResult:
    return ExecutionResult(content=message, is_error=True)


def _capped(content: str, max_bytes: int) -> ExecutionResult:
    """Cut the result to the ceiling, saying so when anything was dropped.

    Measured in bytes rather than characters because the limit exists to bound what is
    reinjected into the context and stored, and the cut may land mid-character — hence the
    tolerant decode, the same one ``http_tool`` performs for the same reason.
    """
    encoded = content.encode()
    if len(encoded) <= max_bytes:
        return ExecutionResult(content=content, is_error=False)
    return ExecutionResult(
        content=encoded[:max_bytes].decode(errors="ignore") + TRUNCATION_NOTICE, is_error=False
    )
