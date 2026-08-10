import pytest

from enxame.domain.models import HttpToolConfig, Tool, ToolKind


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
