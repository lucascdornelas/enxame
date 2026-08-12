"""Tests for the request models — the whole of tool registration that is pure Pydantic.

Every rule here used to be, or was drafted as, an ``if`` inside ``create_tool``. Moving
them onto the model is what these tests are really pinning: a rule that lives on
``ToolCreate`` applies wherever a ``ToolCreate`` is parsed, reports the field it is about,
and appears in the OpenAPI document — none of which is true of a check one handler
remembers to run.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from enxame.api.schemas import AgentCreate, RunCreate, ToolCreate

VALID_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"order_id": {"type": "string"}},
    "required": ["order_id"],
}

VALID_CONFIG: dict[str, Any] = {
    "method": "GET",
    "url_template": "https://api.example.com/orders/{order_id}",
}


def payload(**overrides: Any) -> dict[str, Any]:
    body = {
        "kind": "http",
        "name": "get_order",
        "description": "Look up an order. Use it when the user quotes an order number.",
        "input_schema": VALID_SCHEMA,
        "config": VALID_CONFIG,
    }
    return body | overrides


def locations(exc: ValidationError) -> list[tuple[Any, ...]]:
    return [error["loc"] for error in exc.errors()]


def test_a_well_formed_registration_is_accepted() -> None:
    tool = ToolCreate(**payload())

    assert tool.name == "get_order"
    assert tool.enabled is True


def test_the_stored_config_is_the_parsed_one() -> None:
    """Defaults are filled in once, here, rather than by every later reader of the row.

    A tool registered without ``timeout_seconds`` would otherwise be stored without it,
    and the executor's ceiling would then be applied against a value that is not there.
    """
    tool = ToolCreate(**payload())

    assert tool.config == {
        "method": "GET",
        "url_template": "https://api.example.com/orders/{order_id}",
        "headers": {},
        "body_template": None,
        "auth": {"type": "none", "secret_env": None, "param": None},
        "response_path": None,
        "timeout_seconds": 30,
    }


def test_a_plaintext_url_is_refused() -> None:
    """The domain's own rule, reported against the field the operator has to fix."""
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(config={**VALID_CONFIG, "url_template": "http://api.example.com/x"}))

    assert locations(caught.value) == [("config",)]
    assert "url_template must use https" in str(caught.value)


def test_the_reason_a_config_was_refused_is_one_readable_line() -> None:
    """``str(ValidationError)`` is a multi-line report ending in a documentation link.

    Handed to a client it arrives as a JSON string with newlines in it, echoing the value
    that was rejected. What a browser can show is the field and the reason.
    """
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(config={**VALID_CONFIG, "url_template": "http://api.example.com/x"}))

    message = caught.value.errors()[0]["msg"]
    assert message == "Value error, config.url_template: url_template must use https"


def test_a_config_missing_a_required_field_is_refused() -> None:
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(config={"url_template": "https://api.example.com/x"}))

    assert "config.method" in caught.value.errors()[0]["msg"]


def test_a_kind_with_no_configuration_model_is_refused() -> None:
    """``transform`` is a declared kind with nothing behind it until Phase 3."""
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(kind="transform", config={}))

    assert "no supported configuration in this phase" in str(caught.value)


def test_an_unknown_kind_is_reported_once_and_against_kind() -> None:
    """The config check stands aside when the kind it depends on never validated.

    Otherwise the client is told twice about one mistake, the second time in terms of a
    field whose only fault is that nobody knows what to parse it as. The config here is
    one no supported kind would accept, so a check that guessed a kind would say so.
    """
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(kind="carrier_pigeon", config={"coop": "north"}))

    assert locations(caught.value) == [("kind",)]


@pytest.mark.parametrize(
    "name",
    ["", "GetOrder", "get-order", "get order", "get_order\n", "a" * 65],
    ids=["empty", "uppercase", "hyphen", "space", "trailing-newline", "too-long"],
)
def test_a_name_a_chat_model_cannot_call_is_refused(name: str) -> None:
    """The name is what the provider is asked to call and what a generated class is named.

    The trailing newline is here because it is the classic hole in an anchored pattern:
    Python's own ``re`` lets ``$`` match before one, and a name with a newline in it would
    reach the provider's tool list. Pydantic's Rust engine anchors at end of text, and
    this is what says so.
    """
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(name=name))

    assert locations(caught.value) == [("name",)]


def test_a_body_cannot_smuggle_in_a_column_the_model_does_not_declare() -> None:
    """Unknown keys are dropped, which is half of what keeps ``id`` out of a client's reach.

    The other half is ``create_tool`` naming each column it forwards. Both are needed:
    ``ToolRepository.create`` splats what it is given straight onto the ORM constructor, so
    a model that accepted extra fields would hand the client the whole row through any
    handler that ever passed one along wholesale.
    """
    tool = ToolCreate(**payload(), id="forged", created_at="2000-01-01T00:00:00Z")

    assert set(tool.model_dump()) == {
        "kind",
        "name",
        "description",
        "input_schema",
        "config",
        "enabled",
    }


def test_an_empty_description_is_refused() -> None:
    """The description is what a chat model reads to decide whether to call the tool."""
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(description=""))

    assert locations(caught.value) == [("description",)]


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "string"},
        # Carries properties, so only the declared type is wrong: without this case the
        # "must be type: object" rule could be deleted and the case above would still fail,
        # on the missing properties instead.
        {"type": "string", "properties": {}},
        {"type": "object"},
        {"type": "object", "properties": [{"order_id": {"type": "string"}}]},
        {"type": "object", "properties": {"order_id": ["string"]}},
        {"type": "object", "properties": {}, "required": "order_id"},
        {"type": "object", "properties": {}, "required": [1]},
        {"type": "object", "properties": {}, "required": ["order_id"]},
    ],
    ids=[
        "not-an-object",
        "not-an-object-but-has-properties",
        "no-properties",
        "properties-as-a-list",
        "definition-as-a-list",
        "required-as-a-string",
        "required-of-non-strings",
        "required-names-nothing",
    ],
)
def test_an_input_schema_no_arguments_model_can_be_built_from_is_refused(
    schema: dict[str, Any],
) -> None:
    """Refused at registration, where the operator is standing, rather than mid-run.

    ``graph.tools._build_model`` iterates ``properties`` as a mapping and reads ``type``
    off each definition as a mapping. The shallower check the draft carried — type is
    object and properties is present — lets a list through, and the ``AttributeError``
    then surfaces inside a run, minutes later, with no route back to whoever registered it.
    """
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(input_schema=schema))

    assert locations(caught.value) == [("input_schema",)]


def test_a_schema_with_no_arguments_at_all_is_accepted() -> None:
    """A tool that takes nothing is a tool, and ``required`` is optional in JSON Schema."""
    assert ToolCreate(
        **payload(input_schema={"type": "object", "properties": {}})
    ).input_schema == {
        "type": "object",
        "properties": {},
    }


def test_an_agents_iteration_budget_is_bounded() -> None:
    """The ceiling is what stops one registration from spending a provider budget."""
    with pytest.raises(ValidationError):
        AgentCreate(name="a", objective="b", max_iterations=51)
    with pytest.raises(ValidationError):
        AgentCreate(name="a", objective="b", max_iterations=0)

    assert AgentCreate(name="a", objective="b").max_iterations == 15


def test_an_empty_run_input_is_refused() -> None:
    """A run with no input is a provider call with nothing to answer."""
    with pytest.raises(ValidationError):
        RunCreate(input="")
