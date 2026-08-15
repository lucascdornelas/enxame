from typing import Any

import pytest
from pydantic import ValidationError

from enxame.domain.models import (
    MAX_DELEGATION_DEPTH,
    MAX_SUBAGENTS,
    Agent,
    HttpToolConfig,
    Subagent,
    Tool,
    ToolKind,
)


def test_http_config_rejects_non_https_url():
    with pytest.raises(ValueError, match="https"):
        HttpToolConfig(method="GET", url_template="http://example.com/x")


def test_http_config_accepts_https():
    config = HttpToolConfig(method="GET", url_template="https://example.com/x")
    assert config.timeout_seconds == 30


def test_tool_parses_config_by_kind():
    tool = Tool(
        id="0192f0c0-0000-7000-8000-000000000001",
        kind=ToolKind.HTTP,
        name="get_order",
        description="Looks up an order. Use when the user mentions an order number.",
        input_schema={
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
        config={"method": "GET", "url_template": "https://api.example.com/o/{order_id}"},
    )
    assert isinstance(tool.parsed_config(), HttpToolConfig)


def test_tool_cannot_take_the_name_the_platform_builds_for_itself():
    """``search_knowledge_base`` is assembled per run and never stored (§4.2).

    A registered tool under that name would be bound alongside it: two tools, one name, and a
    model call that resolves to whichever the library reached first. Refused at registration,
    where the operator can rename it, rather than at the run, where nobody can.
    """
    with pytest.raises(ValueError, match="reserved"):
        Tool(
            id="0192f0c0-0000-7000-8000-000000000003",
            kind=ToolKind.HTTP,
            name="search_knowledge_base",
            description="x",
            input_schema={"type": "object", "properties": {}},
            config={"method": "GET", "url_template": "https://example.com"},
        )


def test_tool_rejects_input_schema_that_is_not_object():
    with pytest.raises(ValueError, match="type: object"):
        Tool(
            id="0192f0c0-0000-7000-8000-000000000002",
            kind=ToolKind.HTTP,
            name="bad",
            description="x",
            input_schema={"type": "string"},
            config={"method": "GET", "url_template": "https://example.com"},
        )


def test_a_tool_may_not_take_a_delegation_name() -> None:
    """The other synthetic name, and a family rather than one entry.

    Every subagent a coordinator holds becomes ``delegate_to_<alias>`` (§3.5.4), built by the
    runtime and bound alongside the registered tools. A stored tool under one of those names
    would be a second tool with the same name in front of one model, and the call resolves to
    whichever the library reached first — the same hazard ``search_knowledge_base`` is
    protected from, arriving as a prefix instead of as a word.
    """
    for name in ["delegate_to_pesquisa", "delegate_to_", "delegate_to_x"]:
        with pytest.raises(ValueError, match="reserved"):
            Tool(
                id="0192f0c0-0000-7000-8000-000000000004",
                kind=ToolKind.HTTP,
                name=name,
                description="x",
                input_schema={"type": "object", "properties": {}},
                config={"method": "GET", "url_template": "https://example.com"},
            )


def test_a_tool_whose_name_merely_mentions_delegation_is_allowed() -> None:
    # The guard is a prefix, not a substring: ``delegate`` and ``run_delegate_to_x`` collide
    # with nothing, and refusing them would be this rule reaching past what it protects.
    for name in ["delegate", "delegates", "run_delegate_to_x"]:
        Tool(
            id="0192f0c0-0000-7000-8000-000000000005",
            kind=ToolKind.HTTP,
            name=name,
            description="x",
            input_schema={"type": "object", "properties": {}},
            config={"method": "GET", "url_template": "https://example.com"},
        )


class TestSubagents:
    """Delegation as the domain holds it (§4.3)."""

    def make(self, **overrides: Any) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "alias": "pesquisa",
            "task_hint": "Looks a supplier up in the registry and reports what it found.",
            "agent": Agent(id="a1", name="researcher", objective="Look things up."),
        }
        fields.update(overrides)
        return fields

    def test_a_subagent_carries_the_two_words_the_model_chooses_it_by(self) -> None:
        """The alias becomes the tool name and the hint becomes its description, so both are
        as load-bearing here as ``name`` and ``description`` are on a registered tool."""
        subagent = Subagent(**self.make())

        assert subagent.alias == "pesquisa"
        assert subagent.agent.name == "researcher"

    def test_the_alias_is_constrained_to_what_a_tool_name_may_contain(self) -> None:
        # It is concatenated into ``delegate_to_<alias>`` and handed to a provider as a tool
        # name. A space or a capital there is a tool the vendor refuses, discovered inside a
        # run rather than at registration.
        for bad in ["Pesquisa", "com espaco", "acentuação", "", "x" * 33]:
            with pytest.raises(ValidationError):
                Subagent(**self.make(alias=bad))

    def test_an_agent_holds_no_subagents_until_it_is_given_some(self) -> None:
        assert Agent(id="a", name="n", objective="o").subagents == []

    def test_a_coordinator_carries_the_whole_agent_it_delegates_to(self) -> None:
        """Not a reference. The runtime runs the subagent's own graph, which needs its
        provider, its model and its tools — a name and an id would send the executor back to
        the database from inside a tool call."""
        coordinator = Agent(
            id="c",
            name="coordinator",
            objective="Answer with help.",
            subagents=[Subagent(**self.make())],
        )

        assert coordinator.subagents[0].agent.objective == "Look things up."

    def test_the_ceiling_on_subagents_is_five(self) -> None:
        # §7 fixes it. Above five, the delegation descriptions dominate the prompt and the
        # quality of the choice degrades — which is a failure nobody can see in a log.
        assert MAX_SUBAGENTS == 5

    def test_delegation_goes_exactly_one_level_deep(self) -> None:
        assert MAX_DELEGATION_DEPTH == 1
