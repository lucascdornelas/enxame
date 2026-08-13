"""Agents triggering agents: the graph of ``agent_completion`` links, and its cycles.

A cycle here is **not** an error. An agent that reprocesses until a validation passes is a
deliberate loop and a useful one, so the design says the registration warns rather than
refuses (§5.2.1). What it requires instead is that no loop is unbounded, and in this phase
``MAX_CHAIN_DEPTH`` is the *only* thing providing that — the agent's monthly cost ceiling,
which the design treats as the final barrier, is Phase 4 and does not exist yet.

So the warning is load-bearing, not decorative: it is the moment an operator finds out they
have built a loop, while they are still looking at the form that built it.

The whole graph is read into memory to answer the question. That is deliberate rather than
lazy: the table holds one row per registered link, which is a number an operator types by
hand, and a recursive CTE would be a harder thing to read for a walk over a few dozen edges.
"""

from __future__ import annotations

import uuid
from collections import deque

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.models import AgentRow, TriggerRow
from enxame.domain.models import TriggerType


async def _edges(session: AsyncSession) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Every registered link, as ``(source agent, target agent)``.

    Disabled triggers are included. A link switched off is still a link somebody intends to
    switch on, and warning about the cycle only after it has been enabled would put the
    warning where nobody is looking.
    """
    result = await session.execute(
        select(TriggerRow.source_agent_id, TriggerRow.agent_id).where(
            TriggerRow.type == str(TriggerType.AGENT_COMPLETION),
            TriggerRow.source_agent_id.is_not(None),
        )
    )
    return [(source, target) for source, target in result if source is not None]


async def _names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Agent names for the warning's sentence, because a path of UUIDs explains nothing."""
    if not ids:
        return {}
    result = await session.execute(select(AgentRow.id, AgentRow.name).where(AgentRow.id.in_(ids)))
    return dict(result)


async def describe_cycle(
    session: AsyncSession, *, source_agent_id: uuid.UUID, agent_id: uuid.UUID
) -> str | None:
    """The cycle a link from ``source_agent_id`` to ``agent_id`` would close, if any.

    Answers a sentence naming the agents in the loop, or ``None``. Called *before* the
    trigger is stored, so the proposed edge is added to the graph by hand rather than read
    back out of it.

    The search is for a path from the target back to the source: adding ``source → target``
    creates a cycle exactly when the target can already reach the source. A link an agent
    makes to itself is the shortest case and is caught by the same test.
    """
    if source_agent_id == agent_id:
        names = await _names(session, {agent_id})
        who = names.get(agent_id, str(agent_id))
        return f"{who} would trigger itself; each run starts another, up to MAX_CHAIN_DEPTH"

    outgoing: dict[uuid.UUID, list[uuid.UUID]] = {}
    for source, target in await _edges(session):
        outgoing.setdefault(source, []).append(target)

    # Breadth-first from the proposed target, so the path reported is the shortest one — the
    # loop an operator is most likely to recognise.
    previous: dict[uuid.UUID, uuid.UUID] = {}
    queue = deque([agent_id])
    seen = {agent_id}
    while queue:
        current = queue.popleft()
        if current == source_agent_id:
            break
        for following in outgoing.get(current, []):
            if following in seen:
                continue
            seen.add(following)
            previous[following] = current
            queue.append(following)
    else:
        return None

    path = [source_agent_id]
    while path[-1] != agent_id:
        path.append(previous[path[-1]])
    path.reverse()
    # Closed back to the start, so the sentence reads as the loop it is rather than as a line.
    path.append(source_agent_id)

    names = await _names(session, set(path))
    drawn = " → ".join(names.get(node, str(node)) for node in path)
    return (
        f"this trigger closes a loop: {drawn}. That is allowed — an agent that reprocesses "
        "until a check passes is a legitimate loop — but nothing stops it except "
        "MAX_CHAIN_DEPTH, so make sure it can end."
    )
