"""Domain tools translated into tools a chat model can be asked to call.

This is the boundary. Below it — ``domain`` and ``adapters`` — nothing knows that
LangChain exists; above it, a chat model only ever sees what this module produces. Three
things cross over: the name the model calls, the description that decides *whether* it
calls, and a Pydantic model that validates the arguments before any executor runs.

Failures do not cross over as exceptions. The dispatcher's contract is that ``execute``
returns an error-marked result instead of raising, and this module keeps that promise
intact by turning the result into text the model can read and act on.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, create_model

from enxame.adapters.tool_dispatch import KindExecutor
from enxame.domain.models import Tool
from enxame.domain.protocols import ToolContext

JSON_TO_PYTHON: dict[str, type] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}

# Prefixed rather than left bare because ``is_error`` itself never reaches the model:
# a ToolMessage is a string. Executors in this repository already phrase their failures
# as prose, but that is their prose, not a guarantee of this boundary — an executor that
# returns a bare API error message would otherwise be indistinguishable from an answer.
# Kept to a tag rather than a sentence so it does not restate a message that already
# explains itself.
ERROR_PREFIX = "[tool error] "

# Bounded because tools are user-registered data: an instance with hundreds of tools,
# each edited a few times, should cost a bounded number of generated classes.
MODEL_CACHE_SIZE = 256

_MODEL_CACHE: OrderedDict[str, type[BaseModel]] = OrderedDict()


def schema_cache_key(tool_id: str, content_fingerprint: str) -> str:
    """Identity of a generated arguments model: which tool, and which version of it.

    The fingerprint stands in for the ``updated_at`` a first draft of this module reached
    for. The domain ``Tool`` carries no timestamp — only the database row does — and
    content is the better key anyway: an edit that leaves the schema alone does not throw
    the model away, and a schema that changed by any route cannot go unnoticed.

    It covers the tool's name as well as its schema, because the name becomes the
    generated class's name and a stale class would misreport which tool a validation
    error came from. The tool id leads the key so that entries stay readable, and
    grep-able, as belonging to one registered tool.
    """
    return f"{tool_id}:{content_fingerprint}"


def args_model_for(tool: Tool) -> type[BaseModel]:
    """Return the Pydantic model for ``tool``'s input schema, building it at most once.

    Cached because the alternative is a fresh class per tool per turn: every agent run
    would leave behind types that Pydantic's own machinery keeps referenced.

    Hand-rolled rather than ``lru_cache``d on purpose. ``lru_cache`` keys on all of its
    arguments, and building needs the schema, so the schema would end up in the key
    whatever ``schema_cache_key`` returned — leaving the key decorative and invalidation
    correct only by accident. Here the key is the only thing consulted, so it has to be
    right. The eviction is crude by the same argument: correctness lives in the key, and
    a wrong guess about which entry to drop costs one rebuild.
    """
    # Sorted keys so a schema that was merely reordered keeps its fingerprint. The name
    # is hashed alongside it because the class is built from both.
    material = json.dumps([tool.name, tool.input_schema], sort_keys=True)
    fingerprint = hashlib.sha256(material.encode()).hexdigest()[:16]
    key = schema_cache_key(tool.id, fingerprint)

    cached = _MODEL_CACHE.get(key)
    if cached is not None:
        _MODEL_CACHE.move_to_end(key)
        return cached

    model = _build_model(_model_name(tool), tool.input_schema)
    _MODEL_CACHE[key] = model
    if len(_MODEL_CACHE) > MODEL_CACHE_SIZE:
        _MODEL_CACHE.popitem(last=False)
    return model


def _model_name(tool: Tool) -> str:
    """``get_order`` becomes ``GetOrderArgs``.

    Tool names are constrained to ``[a-z0-9_]`` by the domain model, so this always
    yields a readable class name — which is the point: it is the name that appears in
    Pydantic's validation errors and in any traceback.
    """
    return "".join(part.capitalize() for part in tool.name.split("_")) + "Args"


def _build_model(model_name: str, schema: dict[str, Any]) -> type[BaseModel]:
    """Turn a JSON Schema object into the Pydantic model the model's arguments must satisfy.

    Only the subset that survives the trip to a chat model is honoured: property types,
    their descriptions, and which of them are required.

    Two situations look alike and are not. A property with an **unrecognised** type falls
    back to ``str``: a permissive field lets the call reach an executor that can report
    what actually went wrong, where a rejected one never gets that far. A property that
    declares **no type at all** becomes ``Any``, because that is what the schema said —
    the ``transform`` kind's ``data`` argument carries whatever an earlier step returned,
    as often a list as an object, and typing it ``str`` would reject every real call while
    the schema it was built from claimed to accept anything.
    """
    properties: dict[str, Any] = schema.get("properties", {})
    required: set[str] = set(schema.get("required", []))
    fields: dict[str, Any] = {}

    for name, definition in properties.items():
        declared = definition.get("type")
        description = definition.get("description")
        if declared is None:
            # ``Any`` already admits ``None``, so the optional case needs only the default.
            annotation: Any = Any
        else:
            annotation = JSON_TO_PYTHON.get(declared, str)
            if name not in required:
                # Optional means the model may leave it out, so the field needs both a
                # nullable type and a default; either one alone still forces a value.
                annotation = annotation | None

        if name in required:
            fields[name] = (annotation, Field(description=description))
        else:
            fields[name] = (annotation, Field(default=None, description=description))

    return create_model(model_name, **fields)


def build_structured_tools(
    tools: list[Tool], dispatcher: KindExecutor, context: ToolContext
) -> list[StructuredTool]:
    """Bind each domain tool to ``dispatcher`` and expose it as a callable tool.

    ``dispatcher`` is typed by the executor protocol the adapters layer already defines,
    so anything the dispatcher accepts is accepted here — including the dispatcher
    itself, which satisfies the same shape it demands of its executors.

    ``context`` is fixed when the tools are built, not read when they are called, and
    that is the correct lifetime: a graph is compiled per run, so the run a tool belongs
    to is known before the model has said anything. Closing over it here also means no
    part of the calling convention the model sees carries a run id — the model chooses
    arguments, never which run it is in.
    """
    return [
        StructuredTool.from_function(
            coroutine=_runner_for(tool, dispatcher, context),
            name=tool.name,
            description=tool.description,
            args_schema=args_model_for(tool),
        )
        for tool in tools
    ]


def _runner_for(
    tool: Tool, dispatcher: KindExecutor, context: ToolContext
) -> Callable[..., Awaitable[str]]:
    """Close over one tool, deliberately.

    Defining the coroutine inline in the loop above would capture the loop variable
    rather than its value, and every tool would end up running the last one — with the
    right name, description and schema, so nothing about the resulting tools would look
    wrong.
    """

    async def run(**kwargs: Any) -> str:
        result = await dispatcher.execute(tool, _supplied(kwargs), context)
        return ERROR_PREFIX + result.content if result.is_error else result.content

    return run


def _supplied(arguments: dict[str, Any]) -> dict[str, Any]:
    """Drop the optional arguments the model left out.

    LangChain hands the runner the *validated* arguments, so every optional field the
    model omitted arrives as an explicit ``None``. The payload is the record of what the
    model asked for — it is what gets logged as a run step and what an executor reads —
    and an omission recorded as a null is a different statement. Nothing downstream needs
    the key either: ``templating`` already treats a ``None`` value as a missing
    placeholder. Only ``None`` goes; ``False`` and ``0`` are answers.
    """
    return {name: value for name, value in arguments.items() if value is not None}
