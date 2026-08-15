"""Tests for the request models — the whole of tool registration that is pure Pydantic.

Every rule here used to be, or was drafted as, an ``if`` inside ``create_tool``. Moving
them onto the model is what these tests are really pinning: a rule that lives on
``ToolCreate`` applies wherever a ``ToolCreate`` is parsed, reports the field it is about,
and appears in the OpenAPI document — none of which is true of a check one handler
remembers to run.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from pydantic import ValidationError

from enxame.adapters.chat_models import (
    ANTHROPIC,
    GOOGLE,
    PROVIDERS,
    SUPPORTED_PROVIDERS,
    allowed_params_for,
)
from enxame.api.schemas import AgentCreate, RunCreate, ToolCreate, ToolPatch
from enxame.config import Settings, get_settings

AGENT_BODY: dict[str, Any] = {"name": "support", "objective": "Answer questions about orders."}

EVERY_PROVIDER = sorted(SUPPORTED_PROVIDERS)


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every provider configured, because that is not what most of this file is about.

    ``AgentCreate`` now asks the deployment whether the provider it was given has a key, so
    validating one reads ``Settings`` — which needs the two connection strings as well. The
    tests that are about a *missing* key take one back out.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "goog-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    get_settings.cache_clear()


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


def test_a_transform_without_an_expression_is_refused() -> None:
    """The expression is the whole tool; there is no default worth guessing."""
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(kind="transform", config={}))

    assert "config.expression" in str(caught.value)


def test_an_unparseable_expression_is_refused_at_registration() -> None:
    """§7.3.3: compiled here rather than on the first execution.

    Left to run time, a typo surfaces as a tool error in the middle of an agent run —
    minutes after the form that caused it, and with no route back to whoever typed it.
    """
    with pytest.raises(ValidationError) as caught:
        ToolCreate(**payload(kind="transform", config={"expression": "data[?"}))

    assert "config.expression" in str(caught.value)


def test_a_transform_is_given_the_platforms_input_schema() -> None:
    """The calling convention is generated, and what the registrant sent is discarded.

    The two arguments *are* how the executor is called, so a schema chosen at registration
    could only disagree with it — and the disagreement would show up as a model that keeps
    calling the tool with arguments it then refuses.
    """
    created = ToolCreate(
        **payload(kind="transform", config={"expression": "data"}, input_schema=VALID_SCHEMA)
    )

    assert created.input_schema is not None
    assert set(created.input_schema["properties"]) == {"source_step", "data"}


def test_a_transform_needs_no_input_schema_at_all() -> None:
    """Which is what lets the form drop the field for this kind rather than fake one."""
    body = payload(kind="transform", config={"expression": "data"})
    body.pop("input_schema")

    assert ToolCreate(**body).input_schema is not None


def test_an_http_tool_still_owes_an_input_schema() -> None:
    """Optional on the model does not mean optional for every kind.

    Pydantic does not run field validators over a default, so an omitted ``input_schema``
    reaches no field validator — without the model validator, an HTTP tool would be stored
    with ``None`` and fail when something tried to build its arguments model.
    """
    body = payload()
    body.pop("input_schema")

    with pytest.raises(ValidationError) as caught:
        ToolCreate(**body)

    assert "input_schema is required" in str(caught.value)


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


def test_an_agents_tool_ids_are_parsed_as_uuids() -> None:
    """So that a malformed one is a 422 naming the element, not a 500 from the handler.

    The handler needs real UUIDs for the link rows. Converting them there puts the
    conversion inside the ``try`` that only knows about database errors, and the
    ``ValueError`` leaves as an unhandled exception.
    """
    agent = AgentCreate(name="a", objective="b", tool_ids=["0192f0c0-0000-7000-8000-00000000000a"])

    assert agent.tool_ids == [uuid.UUID("0192f0c0-0000-7000-8000-00000000000a")]
    with pytest.raises(ValidationError) as caught:
        AgentCreate(name="a", objective="b", tool_ids=["nonsense"])
    assert locations(caught.value) == [("tool_ids", 0)]


@pytest.mark.parametrize(
    ("provider", "param"),
    [
        pytest.param(ANTHROPIC, "api_key", id="anthropic-key-by-its-alias"),
        pytest.param(ANTHROPIC, "anthropic_api_key", id="anthropic-key-by-its-field-name"),
        pytest.param(ANTHROPIC, "base_url", id="anthropic-endpoint"),
        pytest.param(ANTHROPIC, "model", id="anthropic-the-field-the-agent-already-has"),
        pytest.param(ANTHROPIC, "default_headers", id="anthropic-headers-nobody-listed"),
        pytest.param(GOOGLE, "api_key", id="google-key-by-its-alias"),
        pytest.param(GOOGLE, "google_api_key", id="google-key-by-its-field-name"),
        pytest.param(GOOGLE, "base_url", id="google-endpoint-by-its-field-name"),
        pytest.param(GOOGLE, "client_options", id="google-endpoint-by-its-alias"),
        pytest.param(GOOGLE, "credentials", id="google-a-second-credential-type"),
        pytest.param(GOOGLE, "client_args", id="google-transport-arguments"),
        pytest.param(GOOGLE, "project", id="google-whose-account-is-billed"),
    ],
)
def test_a_provider_param_the_adapter_would_refuse_is_refused_at_creation(
    provider: str, param: str
) -> None:
    """Refused where the operator is standing, rather than by a run minutes later.

    ``build_chat_model`` has always rejected these — it is the guard that closed four
    credential-exfiltration routes on Anthropic, ``base_url`` among them, and Google brings
    four more of its own — but it runs inside the worker. Without this the agent is saved,
    the 201 says so, and the refusal reaches the operator as a failed run whenever somebody
    next triggers it.
    """
    with pytest.raises(ValidationError) as caught:
        AgentCreate(name="a", objective="b", provider=provider, provider_params={param: "x"})

    assert locations(caught.value) == [("provider_params",)]
    assert param in str(caught.value)


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_the_tuning_parameters_the_adapter_accepts_are_accepted_here(provider: str) -> None:
    """The two checks read one registry, so this cannot become a rule the adapter disagrees with."""
    for param in allowed_params_for(provider):
        agent = AgentCreate(
            name="a",
            objective="b",
            provider=provider,
            # Named alongside the provider, because they are now validated together: an
            # omitted model resolves to the deployment's default, which belongs to whichever
            # provider that deployment prefers and not necessarily to this one.
            model=PROVIDERS[provider].default_model,
            provider_params={param: 1},
        )
        assert agent.provider_params == {param: 1}


def test_a_model_from_another_provider_is_refused_at_the_form() -> None:
    """The exact registration that cost a run in each of the first two live verifications.

    It used to be accepted with a 201 and discovered as a ``404 NOT_FOUND`` inside a worker
    minutes later, phrased in the vendor's words rather than in terms of anything the
    operator had typed. The message names the catalogue because the operator's next question
    is what to pick instead.
    """
    with pytest.raises(ValidationError) as caught:
        AgentCreate(name="a", objective="b", provider=ANTHROPIC, model="gemini-3.5-flash")

    message = str(caught.value)
    assert "gemini-3.5-flash" in message
    assert PROVIDERS[ANTHROPIC].default_model in message


def test_a_misspelled_provider_is_reported_without_a_second_complaint_about_the_model() -> None:
    """One mistake, one message.

    The model check stands aside when the provider it depends on never validated — otherwise
    a typo in ``provider`` produces a second error about a model whose only fault is that
    nobody knows which catalogue to judge it against.
    """
    with pytest.raises(ValidationError) as caught:
        AgentCreate(name="a", objective="b", provider="anthropiq", model="claude-opus-5")

    assert locations(caught.value) == [("provider",)]


def test_the_list_applied_is_the_one_for_the_provider_that_was_named() -> None:
    """The validator's own docstring promised this, and until now it applied one list to both.

    ``max_output_tokens`` is Google's output budget and is not a field Anthropic has;
    ``thinking`` is Anthropic's reasoning budget and is not a field Google has. One shared
    list refuses a legitimate parameter on one provider and accepts, on the other, a name
    that only fails once a run reaches the client.
    """
    assert AgentCreate(
        name="a", objective="b", provider=GOOGLE, provider_params={"max_output_tokens": 8000}
    ).provider_params == {"max_output_tokens": 8000}
    assert AgentCreate(
        name="a",
        objective="b",
        provider=ANTHROPIC,
        model=PROVIDERS[ANTHROPIC].default_model,
        provider_params={"thinking": {}},
    ).provider_params == {"thinking": {}}

    with pytest.raises(ValidationError, match="max_output_tokens"):
        AgentCreate(
            name="a",
            objective="b",
            provider=ANTHROPIC,
            model=PROVIDERS[ANTHROPIC].default_model,
            provider_params={"max_output_tokens": 1},
        )
    with pytest.raises(ValidationError, match="thinking"):
        AgentCreate(name="a", objective="b", provider=GOOGLE, provider_params={"thinking": {}})


def test_a_provider_that_failed_validation_leaves_the_parameters_unjudged() -> None:
    """Field validators run in declaration order, and a failed one is *absent* from ``info.data``.

    Reading ``info.data["provider"]`` would raise ``KeyError`` from inside a validator here —
    a 500 for a request whose only fault is a misspelled provider, and the misspelling would
    never be reported. Standing aside costs nothing: the request is refused either way and
    nothing is stored, and ``build_chat_model`` still holds the line for rows that were.
    """
    with pytest.raises(ValidationError) as caught:
        AgentCreate(name="a", objective="b", provider="openai", provider_params={"base_url": "x"})

    assert locations(caught.value) == [("provider",)]


def test_a_provider_with_no_entry_to_build_it_is_refused_at_creation() -> None:
    """``UnsupportedProviderError`` is otherwise raised in the worker, on every run."""
    with pytest.raises(ValidationError) as caught:
        AgentCreate(name="a", objective="b", provider="openai")

    assert locations(caught.value) == [("provider",)]
    assert AgentCreate(name="a", objective="b").provider in SUPPORTED_PROVIDERS


@pytest.mark.parametrize("provider", EVERY_PROVIDER)
def test_a_provider_this_deployment_has_no_key_for_is_refused_at_creation(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The decision that this is a 422 at the form and not a failure at the run.

    Supported and configured are different questions. A deployment that set only one key
    still *builds* both clients in principle, and an agent created on the other one is a row
    that can never run — discovered by whoever triggers it, which is usually not whoever
    created it. The message has to name the variable, because the fix is in ``.env`` and the
    person reading a 422 in a browser cannot see ``.env`` from there.
    """
    monkeypatch.delenv(PROVIDERS[provider].key_env_var)
    get_settings.cache_clear()

    with pytest.raises(ValidationError) as caught:
        AgentCreate(name="a", objective="b", provider=provider)

    assert locations(caught.value) == [("provider",)]
    assert PROVIDERS[provider].key_env_var in str(caught.value)


def test_the_refusal_names_the_providers_that_would_have_worked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An operator told "not configured" and nothing else has to guess what to pick instead."""
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    get_settings.cache_clear()

    with pytest.raises(ValidationError) as caught:
        AgentCreate(name="a", objective="b", provider=ANTHROPIC)

    assert GOOGLE in str(caught.value)


def test_the_default_provider_and_model_are_the_ones_the_deployment_ships_with() -> None:
    """Three copies of two literals, pinned together here so a change cannot land in one.

    ``Settings`` holds them for the interface to preselect, ``AgentCreate`` for a body that
    omits them, and ``domain.models.Agent`` for a row loaded from a database written before
    either existed. They are literals in the last two on purpose — the domain layer does not
    import ``config``, and a request model's defaults are published in the OpenAPI document
    at import time, so neither can read the environment. Compared against the *shipped*
    defaults rather than a live ``Settings`` so that an operator who overrides
    ``DEFAULT_PROVIDER`` does not fail this.
    """
    shipped = Settings.model_fields
    default = AgentCreate(name="a", objective="b")

    assert default.provider == shipped["default_provider"].default
    assert default.model == shipped["default_model"].default
    assert PROVIDERS[default.provider].default_model == default.model


def test_an_agent_body_cannot_smuggle_in_a_column_the_model_does_not_declare() -> None:
    """Unknown keys are dropped, exactly as for ``ToolCreate`` and for the same reason.

    ``AgentRepository.create`` splats what it is given onto the ORM constructor. ``status``
    is the field that makes this more than tidiness: it is the gate ``run_agent`` and
    ``RunExecutor`` both read, and it is not a client's to set.
    """
    agent = AgentCreate(**{**AGENT_BODY, "id": "forged", "status": "active", "paused_reason": "x"})

    assert set(agent.model_dump()) == {
        "name",
        "objective",
        "guidance",
        "provider",
        "model",
        "provider_params",
        "max_iterations",
        "tool_ids",
        "knowledge_base_ids",
        "subagents",
        "monthly_cap_cents",
    }


def test_an_empty_run_input_is_refused() -> None:
    """A run with no input is a provider call with nothing to answer."""
    with pytest.raises(ValidationError):
        RunCreate(input="")


# --- The deployment's defaults, resolved per request ---


def test_an_omitted_provider_takes_the_deployments_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    """``DEFAULT_PROVIDER`` and ``DEFAULT_MODEL`` are the deployment's, and omitting is asking for them.

    Read at validation rather than at import: a literal default is baked into the published
    OpenAPI schema, so resolving one from the environment at class-definition time would
    freeze whatever the first process to import this module happened to see.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DEFAULT_PROVIDER", ANTHROPIC)
    monkeypatch.setenv("DEFAULT_MODEL", "claude-haiku-4-5")
    get_settings.cache_clear()

    agent = AgentCreate(name="support", objective="Answer questions.")

    assert agent.provider == ANTHROPIC
    assert agent.model == "claude-haiku-4-5"


def test_a_default_provider_with_no_key_is_refused_like_any_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The hole this closed: Pydantic does not validate a field's default.

    While ``provider`` carried a literal, a body that omitted it skipped the refusal
    entirely — the agent was written on a provider this deployment cannot call, and the
    failure surfaced at the first run instead of at the form. Resolving into the input is
    what puts an omitted field through the same check a named one gets.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("DEFAULT_PROVIDER", GOOGLE)
    get_settings.cache_clear()

    with pytest.raises(ValidationError, match="GOOGLE_API_KEY"):
        AgentCreate(name="support", objective="Answer questions.")


class TestReservedToolNames:
    """The names the platform builds for itself, refused where a client can reach them.

    ``domain.models.Tool`` has carried this rule since Phase 1 and argues it at length: a
    stored tool under one of these names is bound to the model beside the synthetic one, and
    the call resolves to whichever the library reached first. But the routes never construct a
    domain ``Tool`` — ``ToolWrite`` is its own model — so the guard was unreachable over HTTP
    for four phases, and ``search_knowledge_base`` could be registered through the API.
    """

    def body(self, name: str) -> dict[str, Any]:
        return {
            "kind": "http",
            "name": name,
            "description": "x",
            "input_schema": {"type": "object", "properties": {}},
            "config": {"method": "GET", "url_template": "https://example.com"},
        }

    def test_the_search_tool_name_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="reserved"):
            ToolCreate(**self.body("search_knowledge_base"))

    def test_a_delegation_name_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="reserved"):
            ToolCreate(**self.body("delegate_to_pesquisa"))

    def test_an_edit_cannot_rename_a_tool_onto_a_reserved_name(self) -> None:
        # The same hazard arriving later. An edit is the half that was easiest to forget.
        with pytest.raises(ValidationError, match="reserved"):
            ToolPatch(name="search_knowledge_base")

    def test_an_ordinary_name_is_untouched(self) -> None:
        assert ToolCreate(**self.body("get_order")).name == "get_order"
