"use client";

import "@xyflow/react/dist/style.css";
import "./topology-controls.css";

import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type NodeMouseHandler,
  type NodeProps,
} from "@xyflow/react";
import { DatabaseIcon, UsersIcon, WrenchIcon } from "lucide-react";
import { useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useI18n } from "@/i18n/context";
import type { Topology, TopologyAgentNode, TopologyNode, TopologyTriggerNode } from "@/lib/api";
import { focusNeighborhood, minZoomFor, sayTriggerType, toFlowGraph } from "@/lib/topology";

import { TopologyPanel } from "./topology-panel";

/**
 * The agent node: name, status, provider/model, and the three counts User Story 6 asks for —
 * an indicator on the node rather than a tool or a knowledge base drawn as one of its own.
 *
 * `data` arrives typed as `NodeProps`'s default rather than as `TopologyAgentNode` directly:
 * React Flow's `NodeTypes` record does not distribute a component's own generic over every
 * node kind it may be asked to render, so the narrower type is recovered here instead of
 * fighting that with a cast at the call site.
 */
function AgentNode({ data }: NodeProps) {
  const { t } = useI18n();
  const agent = data as unknown as TopologyAgentNode;

  const modelDisplay =
    typeof agent.model === "object" && agent.model !== null
      ? ((agent.model as Record<string, unknown>).model as string) || "default"
      : String(agent.model || "default");
  const providerDisplay =
    typeof agent.provider === "string" ? agent.provider : "default";

  return (
    <div className="w-[220px] rounded-lg border bg-card p-3 text-card-foreground shadow-sm ring-1 ring-foreground/10">
      <Handle type="target" position={Position.Top} />
      <div className="flex items-center gap-1.5">
        <span className="truncate text-sm font-medium">{agent.name}</span>
        {agent.status !== "active" && (
          <Badge variant="secondary" className="ml-auto shrink-0 font-normal">
            {agent.status}
          </Badge>
        )}
      </div>
      <p className="mt-0.5 truncate font-mono text-xs text-muted-foreground">
        {providerDisplay}/{modelDisplay}
      </p>
      <div className="mt-2 flex items-center gap-3 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1" title={t("topology.tools")}>
          <WrenchIcon className="size-3" />
          {agent.tool_count}
        </span>
        <span className="inline-flex items-center gap-1" title={t("topology.knowledgeBases")}>
          <DatabaseIcon className="size-3" />
          {agent.knowledge_base_count}
        </span>
        <span className="inline-flex items-center gap-1" title={t("topology.subagents")}>
          <UsersIcon className="size-3" />
          {agent.subagent_count}
        </span>
      </div>
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}

/** The trigger node: an external entry point, with no incoming edge of its own to anchor. */
function TriggerNode({ data }: NodeProps) {
  const { t } = useI18n();
  const trigger = data as unknown as TopologyTriggerNode;
  const typeLabel = sayTriggerType(t, trigger.type);

  return (
    <div className="w-[170px] rounded-lg border border-dashed bg-muted/40 px-3 py-2">
      <div className="flex items-center gap-1.5">
        <span className="text-sm font-medium">{typeLabel}</span>
        {!trigger.enabled && (
          <Badge variant="secondary" className="ml-auto shrink-0 font-normal">
            {t("topology.disabled")}
          </Badge>
        )}
      </div>
      {trigger.cron_expression && (
        <p className="mt-0.5 truncate font-mono text-xs text-muted-foreground">
          {trigger.cron_expression}
        </p>
      )}
      <Handle type="source" position={Position.Bottom} />
    </div>
  );
}

const NODE_TYPES = { agent: AgentNode, trigger: TriggerNode };

/**
 * The topology screen's graph: read-only, laid out automatically, zoomable and pannable.
 *
 * No transformation logic of its own — `lib/topology.ts` turns the API's response into
 * React Flow's nodes and edges, including the layout, the edge styling and the neighbourhood
 * cut for a focused view, and this component only orchestrates rendering and the small bit of
 * UI state: which node is selected, and which node (if any) the view is focused on.
 */
export function TopologyGraph({
  topology,
  interactivePanel = true,
}: {
  topology: Topology;
  interactivePanel?: boolean;
}) {
  const { t } = useI18n();
  const fullGraph = useMemo(() => toFlowGraph(topology), [topology]);
  const [selected, setSelected] = useState<TopologyNode | null>(null);
  const [focusedId, setFocusedId] = useState<string | null>(null);

  // The general view when nothing is focused, or `focusNeighborhood`'s cut of it — recomputed
  // only when the graph or the focus target changes, not on every render.
  const displayed = useMemo(
    () => (focusedId === null ? fullGraph : focusNeighborhood(fullGraph, focusedId)),
    [fullGraph, focusedId],
  );

  // Derived from whichever graph is actually on screen, not the library's flat default: a
  // swarm too wide to fit at zoom 0.5 otherwise clamps there, stranding most of it — orphan
  // agents and every trigger among them — outside the view with no sign anything is missing.
  const minZoom = useMemo(() => minZoomFor(displayed), [displayed]);

  // Names for the ids a coordinator's subagents carry — built once from the graph's own agent
  // nodes (every agent is one, orphan or not) rather than fetched again for the panel.
  const agentNameById = useMemo(() => {
    const byId = new Map<string, string>();
    for (const node of topology.nodes) {
      if (node.kind === "agent") byId.set(node.id, node.name);
    }
    return byId;
  }, [topology]);

  const onNodeClick: NodeMouseHandler = (_event, node) => {
    if (!interactivePanel) return;
    setSelected(node.data as TopologyNode);
  };

  if (fullGraph.nodes.length === 0) {
    return (
      <p className="rounded-lg border border-dashed p-10 text-center text-sm text-muted-foreground">
        {t("topology.empty")}
      </p>
    );
  }

  return (
    <div>
      <div className="flex items-start gap-4">
        <div className="h-[70vh] flex-1 overflow-hidden rounded-lg border">
          <ReactFlow
            // Remounted on every focus change, which is also what makes `fitView` frame the
            // new subset instead of keeping whatever pan/zoom the previous view was left at —
            // the prop only runs once per mount, and a focused view is exactly the moment the
            // viewport needs to move.
            key={focusedId ?? "__all__"}
            nodes={displayed.nodes}
            edges={displayed.edges}
            nodeTypes={NODE_TYPES}
            fitView
            minZoom={minZoom}
            onNodeClick={onNodeClick}
            // The attribution stays: hiding it needs a React Flow Pro subscription, which this
            // deployment does not have.
            // Read-only in this phase (Out of Scope: no drag-to-connect, no saved position) —
            // nodes may still be dragged for a better view, since nothing here persists it.
            nodesConnectable={false}
            elementsSelectable={true}
          >
            <Background />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        {/* Beside the canvas rather than over it: closing it is `setSelected(null)`, a local
            state change, which is what keeps the operator on /topology without a route to
            navigate back from — ticket 02's own requirement. */}
        {selected && interactivePanel && (
          <TopologyPanel
            node={selected}
            agentNameById={agentNameById}
            onClose={() => setSelected(null)}
            onFocus={setFocusedId}
          />
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-4 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block w-5 border-t-2 border-foreground/50" />
          {t("topology.legend.delegation")}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block w-5 border-t-2 border-dashed border-foreground/50" />
          {t("topology.legend.chaining")}
        </span>
        {/* Reachable whether or not a panel happens to be open — the one place a focused view
            could otherwise strand the operator with no way back to the general graph. */}
        {focusedId !== null && (
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="ml-auto"
            onClick={() => setFocusedId(null)}
          >
            {t("topology.seeAll")}
          </Button>
        )}
      </div>
    </div>
  );
}
