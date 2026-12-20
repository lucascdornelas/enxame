"""``search_knowledge_base``: the tool the platform builds instead of storing.

Every other tool a model sees is a row an operator registered. This one is assembled from the
bases the agent holds and lives exactly as long as the graph does (§4.2) — there is nothing to
register, because there is nothing an operator could usefully configure about it: the name is
fixed, the argument is a question, and which bases it covers is already recorded by the
agent's associations.

It sits beside ``graph.tools`` rather than inside it because the two translate different
things. That module turns a *stored* tool's JSON Schema into a Pydantic model and routes the
call to a dispatcher; this one has a fixed schema and one destination. Sharing a module would
mean one file where half the code is about a generality the other half does not have.

**The description is the whole decision procedure.** It is the only text the model reads when
deciding whether to search, so it enumerates each base and repeats the base's own description
verbatim. A base missing from it is a base the agent never thinks to consult — and that
failure looks like nothing at all: the agent simply answers from what it already knows.
"""

from __future__ import annotations

import uuid
from typing import Protocol

import structlog
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from enxame.domain.models import KnowledgeBaseRef
from enxame.graph.tools import ERROR_PREFIX

logger = structlog.get_logger(__name__)

# The name the model calls, the name the runtime matches a result against when deciding to
# emit a ``retrieval`` step, and a name no registered tool may take — see
# ``domain.models.RESERVED_TOOL_NAMES``.
SEARCH_TOOL_NAME = "search_knowledge_base"


class SearchArgs(BaseModel):
    """One argument, deliberately.

    A base to search, or a number of results, would be a knob the model has no basis for
    choosing and every opportunity to get wrong — and both are already decided: the agent's
    associations say which bases, and §5.4.2 says five.
    """

    query: str = Field(
        description="What to look for, phrased as the question or statement to match against."
    )


class KnowledgeSearch(Protocol):
    """What this tool needs in order to answer, declared where it is consumed.

    Structural, like every other port in this codebase: ``services.KnowledgeSearcher``
    satisfies it without importing this module, which is what keeps ``graph`` from depending
    on ``services``.
    """

    async def search_as_json(
        self, bases: list[KnowledgeBaseRef], query: str, workspace_id: uuid.UUID | None = None
    ) -> str: ...


def describe(bases: list[KnowledgeBaseRef]) -> str:
    listed = "\n".join(f"- {base.name}: {base.description}" for base in bases)
    return (
        "Searches the documentation attached to this agent and returns the passages that "
        "match, each with the document it came from so you can cite it. Use it before "
        "answering anything the following collections might cover:\n"
        f"{listed}\n"
        "An empty list of hits means these collections say nothing about the question — "
        "not that the answer is no."
    )


def build_knowledge_tool(
    bases: list[KnowledgeBaseRef],
    search: KnowledgeSearch,
    workspace_id: uuid.UUID | None = None,
) -> StructuredTool:
    """The search tool for one agent's bases, bound to the searcher that answers it.

    ``bases`` is closed over rather than passed by the model, for the reason ``ToolContext``
    is closed over in ``graph.tools``: which bases an agent may search is a property of the
    agent, and nothing about the calling convention the model sees should suggest otherwise.
    """

    async def run(query: str) -> str:
        try:
            try:
                return await search.search_as_json(bases, query, workspace_id=workspace_id)
            except TypeError:
                return await search.search_as_json(bases, query)
        except Exception as exc:  # noqa: BLE001 - the tool boundary reports, never raises
            # The same promise ``graph.tools`` makes for every registered tool: a failure
            # crosses this boundary as text the model can read, never as an exception. An
            # exception raised inside the tools node takes the whole run down — so an
            # embedding provider refusing one request would end a run that could have
            # answered from what it already knew, and the run's error would name the
            # provider rather than the search.
            #
            # ``ERROR_PREFIX`` is the wire format that boundary already uses, and it is what
            # keeps this out of the ``retrieval`` step: a failed search is not a search that
            # found nothing, and the timeline has to keep the two apart.
            logger.warning("knowledge.search_failed", error=str(exc))
            return f"{ERROR_PREFIX}the knowledge search failed: {exc}"

    return StructuredTool.from_function(
        coroutine=run,
        name=SEARCH_TOOL_NAME,
        description=describe(bases),
        args_schema=SearchArgs,
    )
