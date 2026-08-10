from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


class MissingPlaceholderError(Exception):
    """Template placeholder missing from the tool input."""


class InvalidHeaderValueError(Exception):
    """Rendered header value contains a carriage return or line feed."""


def _lookup(name: str, values: dict[str, Any]) -> str:
    if name not in values or values[name] is None:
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


def render_header_value(template: str, values: dict[str, Any]) -> str:
    """Render a header value, rejecting CR/LF.

    A carriage return or line feed in a header value lets a caller forge extra
    headers. httpx accepts such a value at build_request time, so this is the
    only place the request is guaranteed to be checked.
    """
    rendered = render_text(template, values)
    if "\r" in rendered or "\n" in rendered:
        raise InvalidHeaderValueError("header value must not contain carriage return or line feed")
    return rendered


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
