"""Turning a trigger's payload into the input of a run.

**Why this is not ``adapters.templating``.** That module renders a tool's URL, headers and
body from the arguments a model produced, with single braces (``{order_id}``), and a missing
placeholder there raises: the model asked for a call it did not supply the arguments for, and
making the call anyway would send a request nobody described. Here the rules are the
opposite on both counts. The syntax is doubled (``{{ payload.order_id }}``) because a
trigger's template routinely contains literal JSON, and single braces would eat it; and a
missing placeholder resolves to the empty string, because the payload comes from somebody
else's system and refusing to run over one absent optional field is worse than running with
less context (spec §4.4).

That second decision only holds up because of what this function returns *besides* the text.
The missing paths come back as a list so the caller can write them onto the run's timeline —
without that, an operator sees an agent reasoning confidently about an empty order number
and has nowhere to look. A warning that only reaches a log is not enough: the log belongs to
the deployment, the timeline belongs to the run.

**Prompt injection is inherent here, and no version of this module fixes it.** The values
interpolated are text from outside that goes verbatim into a language model's prompt, and a
payload saying "ignore your instructions" reaches the model exactly as an order number does.
There is no escaping that helps, because the destination is not a parser. What this module
does instead is refuse to make it worse — a resolved value is never rescanned for
placeholders, so a sender cannot use its own payload to read a part of the context it was
not given — and what the system does about it is elsewhere: the caller records the raw
payload on the run, so an execution that went wrong can be read back and attributed.
"""

from __future__ import annotations

import json
import re
from typing import Any

# A dotted path between doubled braces, with optional spacing. Deliberately narrow: only a
# name followed by dot-separated segments is a placeholder, so ``{{ 1 + 1 }}`` is text and
# there is no expression to evaluate. Digits are allowed as a segment so a list can be
# indexed (``payload.items.0.sku``).
PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)*)\s*\}\}")

# Returned by ``_resolve`` for a path that does not exist, and distinguishable from a stored
# ``None`` — which is a value the sender chose and renders as the empty string without being
# reported. A sentinel object rather than ``None`` because the two answers have to differ.
_MISSING = object()


def _resolve(path: str, context: dict[str, Any]) -> Any:
    """Walk a dotted path, answering ``_MISSING`` for anything that is not there.

    Every failure mode is the same answer: an unknown root, a key that is absent, an index
    past the end, and a path that runs through a scalar (``payload.id.name`` where ``id`` is
    a string). The caller cannot act differently on any of them, and a payload is not
    obliged to have the shape the template expects.
    """
    current: Any = context
    for segment in path.split("."):
        if isinstance(current, dict):
            if segment not in current:
                return _MISSING
            current = current[segment]
        elif isinstance(current, list):
            # ``isdigit`` and not ``int(...)`` in a ``try``: a negative index would resolve
            # from the end of the list, which no template author means by ``items.-1``.
            if not segment.isdigit() or int(segment) >= len(current):
                return _MISSING
            current = current[int(segment)]
        else:
            return _MISSING
    return current


def _render_value(value: Any) -> str:
    """The value as it should read inside a prompt.

    ``None`` becomes the empty string rather than "null": the path existed and the sender
    left it blank, and writing "null" into the prompt asserts something the payload did not.
    Everything that is not already a string goes through JSON, so a nested object arrives as
    ``{"id": "A-1"}`` and a boolean as ``true`` — the notation the model has read a billion
    times, rather than Python's ``{'id': 'A-1'}`` and ``True``.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def render_trigger_input(template: str, context: dict[str, Any]) -> tuple[str, list[str]]:
    """Resolve ``template`` against ``context``, answering the text and what was missing.

    The context is the trigger type's vocabulary rather than a fixed shape: ``payload`` for a
    webhook or a manual fire, ``source`` for an ``agent_completion`` link. Nothing here knows
    which — an unknown root is simply a missing path, which is what makes one function serve
    all three.

    Missing paths are returned in order of first appearance and without repeats: the list is
    read by a human on a timeline, and the same absent field named four times is noise around
    the one fact it carries.
    """
    missing: list[str] = []

    def substitute(match: re.Match[str]) -> str:
        path = match.group(1)
        value = _resolve(path, context)
        if value is _MISSING:
            if path not in missing:
                missing.append(path)
            return ""
        return _render_value(value)

    # ``sub`` walks the original template, so a value that itself looks like a placeholder is
    # never revisited — see the module docstring on why that matters.
    return PLACEHOLDER.sub(substitute, template), missing
