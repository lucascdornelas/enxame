"""Tests for the translation of domain tools into chat-model tools.

Nothing here goes near a model or a network. The dispatcher is a double that records
what it was handed, because the guarantee worth having is not "the call returned
something" but "the call reached *that* tool with *those* arguments" — the two only
differ when a binding is wrong, which is exactly the bug this boundary invites.

The assertions about the generated arguments model read it as a Pydantic class
(``args_schema.model_fields``). That is how ``langchain-core`` 1.5 stores a model class
handed to ``StructuredTool``; if a future version stores the JSON schema instead, the
guarantee to preserve is the one spelled out in the test names — which fields exist and
which of them the model must supply — not the way it is read here.
"""

from __future__ import annotations

from typing import Any

from enxame.adapters.http_tool import ExecutionResult
from enxame.domain.models import Tool, ToolKind
from enxame.domain.protocols import ToolContext
from enxame.graph.tools import args_model_for, build_structured_tools, schema_cache_key

CONTEXT = ToolContext(run_id="0192f0c0-0000-7000-8000-0000000000ff")

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "order_id": {"type": "string", "description": "the order number"},
        "detailed": {"type": "boolean"},
    },
    "required": ["order_id"],
}


class StubDispatcher:
    """A stand-in dispatcher that remembers what it was asked to run."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.contexts: list[ToolContext] = []

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        self.calls.append((tool.name, payload))
        self.contexts.append(context)
        return ExecutionResult(content="result", is_error=False, status_code=200)


class FailingDispatcher:
    """A dispatcher whose result is error-marked but whose text does not say so."""

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        return ExecutionResult(content="it failed badly", is_error=True, status_code=500)


def make_tool(name: str = "get_order", **overrides: Any) -> Tool:
    fields: dict[str, Any] = {
        "id": "0192f0c0-0000-7000-8000-000000000030",
        "kind": ToolKind.HTTP,
        "name": name,
        "description": "Looks up an order. Use it when the user mentions an order number.",
        "input_schema": SCHEMA,
        "config": {"method": "GET", "url_template": "https://api.x.com/o/{order_id}"},
    }
    fields.update(overrides)
    return Tool(**fields)


def test_builds_one_structured_tool_per_domain_tool() -> None:
    """Order and names are preserved: the model addresses tools by the registered name."""
    tools = build_structured_tools([make_tool("a"), make_tool("b")], StubDispatcher(), CONTEXT)

    assert [tool.name for tool in tools] == ["a", "b"]


def test_the_description_is_preserved_for_the_model() -> None:
    """The description is the only thing telling the model *when* to call the tool.

    Rewriting or trimming it here would silently change tool selection behaviour for
    every agent, from a layer nobody looks at when a tool stops being chosen.
    """
    tool = build_structured_tools([make_tool()], StubDispatcher(), CONTEXT)[0]

    assert "order number" in tool.description


def test_the_arguments_model_reflects_required_and_optional_fields() -> None:
    """A required field declared optional lets the model omit what the tool needs.

    The reverse is just as bad: an optional field turned required makes the model
    invent a value rather than leave it out.
    """
    tool = build_structured_tools([make_tool()], StubDispatcher(), CONTEXT)[0]

    fields = tool.args_schema.model_fields
    assert set(fields) == {"order_id", "detailed"}
    assert fields["order_id"].is_required() is True
    assert fields["detailed"].is_required() is False


def test_json_schema_types_become_python_types() -> None:
    """Validation happens against these types before the payload reaches the tool.

    A type mapped wrong would let a string through where the API expects a number, and
    the failure would surface as somebody else's 400.
    """
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "count": {"type": "integer"},
            "ratio": {"type": "number"},
            "flag": {"type": "boolean"},
            "items": {"type": "array"},
            "extra": {"type": "object"},
        },
        "required": ["text", "count", "ratio", "flag", "items", "extra"],
    }
    model = args_model_for(make_tool(input_schema=schema))

    annotations = {name: field.annotation for name, field in model.model_fields.items()}
    assert annotations == {
        "text": str,
        "count": int,
        "ratio": float,
        "flag": bool,
        "items": list,
        "extra": dict,
    }


def test_a_property_with_no_declared_type_accepts_any_value() -> None:
    """The ``transform`` kind's ``data`` argument, and the reason the fallback is split.

    An untyped property is the schema saying "anything". Reading it as ``str`` — which the
    old ``get(type, "string")`` default did — would reject every list and every object a
    previous step could hand over, which is most of them, while the registered schema went
    on claiming otherwise.
    """
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {"data": {"description": "inline data"}},
    }
    model = args_model_for(make_tool(input_schema=schema))

    assert model(data=[1, 2, 3]).data == [1, 2, 3]
    assert model(data={"a": 1}).data == {"a": 1}
    assert model().data is None


def test_an_unrecognised_type_still_falls_back_to_a_string() -> None:
    """The other half of the split, kept as it was.

    A type this translation does not know is a registration mistake, and a permissive
    field lets the call reach an executor that can name the real problem.
    """
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {"when": {"type": "date-time"}},
        "required": ["when"],
    }
    model = args_model_for(make_tool(input_schema=schema))

    assert model.model_fields["when"].annotation is str


def test_the_field_description_reaches_the_model() -> None:
    """The per-field description is half of what the model uses to fill an argument."""
    model = args_model_for(make_tool())

    assert model.model_fields["order_id"].description == "the order number"


async def test_an_invocation_reaches_the_dispatcher() -> None:
    """The arguments arrive untouched, and the tool's output is what the model reads."""
    dispatcher = StubDispatcher()
    tool = build_structured_tools([make_tool()], dispatcher, CONTEXT)[0]

    output = await tool.ainvoke({"order_id": "42"})

    assert output == "result"
    assert dispatcher.calls == [("get_order", {"order_id": "42"})]


async def test_the_context_reaches_the_dispatcher() -> None:
    """Which run a call belongs to travels with the call, not with the executor.

    ``transform`` resolves ``source_step`` against this run and refuses any other, so a
    context that arrived empty — or worse, carried the previous run's id — would turn a
    boundary of isolation into a suggestion. Asserted at this boundary because it is the
    one place the id is attached to a call the model makes.
    """
    dispatcher = StubDispatcher()
    tool = build_structured_tools([make_tool()], dispatcher, CONTEXT)[0]

    await tool.ainvoke({"order_id": "42"})

    assert dispatcher.contexts == [CONTEXT]


async def test_each_structured_tool_calls_its_own_domain_tool() -> None:
    """Every tool must stay bound to the one it was built from, not to the last of the batch.

    Closing over the loop variable would bind them all to the final tool, and the mistake
    is invisible from the outside: names, descriptions and schemas would all still be
    right while every call ran the wrong tool.
    """
    dispatcher = StubDispatcher()
    first, second = build_structured_tools(
        [make_tool("first_tool"), make_tool("second_tool")], dispatcher, CONTEXT
    )

    await first.ainvoke({"order_id": "1"})
    await second.ainvoke({"order_id": "2"})

    assert dispatcher.calls == [
        ("first_tool", {"order_id": "1"}),
        ("second_tool", {"order_id": "2"}),
    ]


async def test_an_omitted_optional_argument_is_not_sent_as_a_null() -> None:
    """What reaches the tool is what the model asked for, not what validation filled in.

    LangChain hands over the validated arguments, so an unmentioned optional field
    arrives as an explicit ``None``. Passing that on would record an omission as a null
    in the run step and hand executors a key the model never chose to set.
    """
    dispatcher = StubDispatcher()
    tool = build_structured_tools([make_tool()], dispatcher, CONTEXT)[0]

    await tool.ainvoke({"order_id": "42"})

    assert dispatcher.calls == [("get_order", {"order_id": "42"})]


async def test_a_supplied_false_argument_is_still_sent() -> None:
    """``false`` is an answer, and dropping it would flip the tool's behaviour."""
    dispatcher = StubDispatcher()
    tool = build_structured_tools([make_tool()], dispatcher, CONTEXT)[0]

    await tool.ainvoke({"order_id": "42", "detailed": False})

    assert dispatcher.calls == [("get_order", {"order_id": "42", "detailed": False})]


async def test_a_tool_error_comes_back_as_text_instead_of_raising() -> None:
    """A failed tool call is a turn in the conversation, not the end of the run.

    Raising here would tear down a run because someone else's API answered 500, when the
    model is perfectly able to read the failure and try something else.
    """
    tool = build_structured_tools([make_tool()], FailingDispatcher(), CONTEXT)[0]

    output = await tool.ainvoke({"order_id": "42"})

    assert "it failed badly" in output


async def test_an_error_result_is_marked_as_an_error_in_the_text() -> None:
    """Without a marker, a failure the executor phrased neutrally reads as an answer.

    ``is_error`` never reaches the model — only this string does — so dropping the flag
    would leave the model treating "it failed badly" as the result it asked for.
    """
    marked = await build_structured_tools([make_tool()], FailingDispatcher(), CONTEXT)[0].ainvoke(
        {"order_id": "42"}
    )
    plain = await build_structured_tools([make_tool()], StubDispatcher(), CONTEXT)[0].ainvoke(
        {"order_id": "42"}
    )

    assert marked != "it failed badly"
    assert plain == "result"


def test_the_cache_key_changes_with_the_schema_fingerprint() -> None:
    """The key exists to be invalidated: an edited schema must not reuse the old model."""
    assert schema_cache_key("id-1", "fingerprint-a") != schema_cache_key("id-1", "fingerprint-b")


def test_the_cache_key_separates_tools_that_share_a_schema() -> None:
    """Two tools with identical schemas still get their own model.

    The generated class is named after the tool, and that name is what a validation
    error quotes — sharing one class between tools would misattribute every such error.
    """
    assert schema_cache_key("id-1", "same") != schema_cache_key("id-2", "same")


def test_the_arguments_model_is_reused_for_an_unchanged_tool() -> None:
    """Rebuilding a class per call would leak a new type on every run of every agent."""
    assert args_model_for(make_tool()) is args_model_for(make_tool())


def test_a_changed_schema_produces_a_new_arguments_model() -> None:
    """Caching may not outlive the schema it was built from.

    A tool edited in the interface has the same id as before, so an id-only key would
    keep validating against the schema the tool no longer declares.
    """
    edited = dict(SCHEMA, properties=dict(SCHEMA["properties"], note={"type": "string"}))

    model = args_model_for(make_tool(input_schema=edited))

    assert set(model.model_fields) == {"order_id", "detailed", "note"}


def test_a_renamed_tool_gets_a_freshly_named_model() -> None:
    """The key has to cover everything the class is built from, not only the schema.

    Both fixtures below carry the same id and the same schema and differ only in name —
    a key blind to the name would hand the second tool a class named after the first,
    and every validation error it raised would name the wrong tool.
    """
    first = args_model_for(make_tool("alpha_tool"))
    second = args_model_for(make_tool("beta_tool"))

    assert first.__name__ != second.__name__


def test_the_generated_model_is_named_after_the_tool() -> None:
    """The class name is what Pydantic quotes when validation fails.

    One shared name for every tool turns "1 validation error for ToolInput" into a
    message that identifies nothing.
    """
    model = args_model_for(make_tool("get_order"))

    assert "get_order" in model.__name__ or "GetOrder" in model.__name__
