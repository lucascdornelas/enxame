"""The topology graph: how agents, triggers, delegations and chains connect right now.

One route, in the shape ``routes/stats.py`` already uses: read everything two repository
calls already load, and assemble nodes and edges in Python rather than adding a query.
``AgentRepository.list()`` eager-loads ``tools``, ``knowledge_bases`` and ``subagents`` per
row through ``_agent_load()``, which is what lets the counts and the delegation edges come
from the same read that built the agent list.

``agent_completion`` triggers are folded into ``chaining`` edges rather than published as
nodes: the row exists in ``triggers``, but what an operator wants to see on this screen is the
relation between the two agents, not the trigger record behind it. ``cron``/``webhook``/
``manual`` triggers have no agent on their own side, so they stay nodes.

A cycle of chaining edges (A -> B -> A) is a legitimate loop by design, bounded elsewhere by
``MAX_CHAIN_DEPTH`` — nothing here detects or refuses one, and the graph is drawn exactly as
the tables describe it.
"""

from __future__ import annotations

from fastapi import APIRouter

from enxame.api.deps import RequireViewerDep, SessionDep, WorkspaceDep
from enxame.api.schemas import (
    TopologyAgentNode,
    TopologyEdge,
    TopologyNode,
    TopologyOut,
    TopologyTriggerNode,
)
from enxame.db.repositories import AgentRepository, TriggerRepository
from enxame.domain.models import TriggerType

router = APIRouter(prefix="/topology", tags=["topology"])


@router.get("", response_model=TopologyOut)
async def get_topology(
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireViewerDep,
) -> TopologyOut:
    """Every agent and external trigger, wired the way they are registered right now.

    Archived agents are included, unlike ``list_agents``'s default (§ this ticket's spec):
    an archived agent's delegations and chains are still facts about how the swarm is wired,
    and hiding the node would leave an edge pointing at nothing the graph can show.
    """
    agents = await AgentRepository(session).list(
        workspace_id=workspace.id, include_archived=True
    )
    triggers = await TriggerRepository(session).list(workspace_id=workspace.id)

    nodes: list[TopologyNode] = [
        TopologyAgentNode(
            id=str(agent.id),
            name=agent.name,
            status=agent.status,
            provider=agent.provider,
            model=agent.model,
            tool_count=len(agent.tools),
            knowledge_base_count=len(agent.knowledge_bases),
            subagent_count=len(agent.subagents),
        )
        for agent in agents
    ]
    edges: list[TopologyEdge] = [
        TopologyEdge(from_id=str(agent.id), to_id=str(link.subagent_id), kind="delegation")
        for agent in agents
        for link in agent.subagents
    ]

    for trigger in triggers:
        if trigger.type == str(TriggerType.AGENT_COMPLETION):
            # ``source_agent_id`` is required for this type (``TriggerCreate`` refuses its
            # absence), so this is never ``None`` on a row that reached the database.
            edges.append(
                TopologyEdge(
                    from_id=str(trigger.source_agent_id),
                    to_id=str(trigger.agent_id),
                    kind="chaining",
                    enabled=trigger.enabled,
                )
            )
            continue
        nodes.append(
            TopologyTriggerNode(
                id=str(trigger.id),
                type=trigger.type,
                enabled=trigger.enabled,
                cron_expression=(
                    trigger.cron_expression if trigger.type == str(TriggerType.CRON) else None
                ),
            )
        )
        edges.append(
            TopologyEdge(from_id=str(trigger.id), to_id=str(trigger.agent_id), kind="trigger")
        )

    return TopologyOut(nodes=nodes, edges=edges)
