from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class MissingPlaceholderError(Exception):
    """Template placeholder missing from the tool input."""


def _lookup(name: str, values: dict[str, Any]) -> str:
    if name not in values:
        raise MissingPlaceholderError(f"missing placeholder in input: {name}")
    return str(values[name])


def render_url(template: str, values: dict[str, Any]) -> str:
    """Resolve placeholders with percent-encoding.

    Encoding prevents a value from introducing new path segments or query
    parameters.
    """
    return PLACEHOLDER.sub(lambda m: quote(_lookup(m.group(1), values), safe=""), template)


def render_text(template: str, values: dict[str, Any]) -> str:
    """Resolve placeholders without encoding — for headers and body values."""
    return PLACEHOLDER.sub(lambda m: _lookup(m.group(1), values), template)


def render_json(template: Any, values: dict[str, Any]) -> Any:
    """Resolve placeholders in the values of a JSON-like structure.

    The structure is preserved: keys are never interpreted, and no rendered
    value is re-parsed as JSON.
    """
    if isinstance(template, str):
        return render_text(template, values)
    if isinstance(template, dict):
        return {key: render_json(value, values) for key, value in template.items()}
    if isinstance(template, list):
        return [render_json(item, values) for item in template]
    return template
