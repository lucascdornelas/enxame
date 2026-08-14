"""Reading a reply's token counts, in the one place both callers can share.

Two adapters call a chat model and have to report what it cost — the agent runtime, per
event, and the memory builder, once. The reading is small and entirely about a library's
shape (``usage_metadata``, and a nested ``input_token_details``), which is exactly the kind
of thing that gets copied and then diverges: one of the copies stops reading cache tokens,
and the only symptom is a cost figure that is quietly too high.
"""

from __future__ import annotations

from langchain_core.messages import BaseMessage

from enxame.domain.events import Usage


def usage_from(message: BaseMessage) -> Usage:
    """A reply's token counts, tolerating a provider that reported none."""
    metadata = getattr(message, "usage_metadata", None) or {}
    details = metadata.get("input_token_details") or {}
    return Usage(
        input_tokens=metadata.get("input_tokens", 0),
        output_tokens=metadata.get("output_tokens", 0),
        cache_read_tokens=details.get("cache_read", 0),
    )
