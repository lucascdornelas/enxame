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
import { useI18n } from "@/i18n/context";
import type { Topology, TopologyAgentNode, TopologyNode, TopologyTriggerNode } from "@/lib/api";
import { sayTriggerType, toFlowGraph } from "@/lib/topology";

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
        {agent.provider}/{agent.model}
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
 * React Flow's nodes and edges, including the layout and the edge styling, and this component
 * only orchestrates rendering and the small bit of UI state (which node is selected). The
 * "focus here" / "see everything" view switch is ticket 03.
 */
export function TopologyGraph({ topology }: { topology: Topology }) {
  const { t } = useI18n();
  const { nodes, edges } = useMemo(() => toFlowGraph(topology), [topology]);
  const [selected, setSelected] = useState<TopologyNode | null>(null);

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
    setSelected(node.data as TopologyNode);
  };

  if (nodes.length === 0) {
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
            nodes={nodes}
            edges={edges}
            nodeTypes={NODE_TYPES}
            fitView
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
        {selected && (
          <TopologyPanel
            node={selected}
            agentNameById={agentNameById}
            onClose={() => setSelected(null)}
          />
        )}
      </div>
      <div className="mt-3 flex items-center gap-4 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block w-5 border-t-2 border-foreground/50" />
          {t("topology.legend.delegation")}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block w-5 border-t-2 border-dashed border-foreground/50" />
          {t("topology.legend.chaining")}
        </span>
      </div>
    </div>
  );
}
