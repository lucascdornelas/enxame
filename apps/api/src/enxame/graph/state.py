"""The state a run carries between nodes.

Two fields, and neither is incidental. ``messages`` is reduced by ``add_messages``
rather than replaced, so a node returns only what it produced and the history is the
graph's business — the alternative is every node reading and rewriting the whole
conversation. ``iteration`` is a plain integer with the default last-write-wins
reduction, because exactly one node advances it.
"""

from __future__ import annotations

from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    iteration: int
