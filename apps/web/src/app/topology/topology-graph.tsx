"use client";

import "@xyflow/react/dist/style.css";

import { Background, Controls, Handle, Position, ReactFlow, type NodeProps } from "@xyflow/react";
import { DatabaseIcon, UsersIcon, WrenchIcon } from "lucide-react";
import { useMemo } from "react";

import { Badge } from "@/components/ui/badge";
import { useI18n } from "@/i18n/context";
import type { Topology, TopologyAgentNode, TopologyTriggerNode } from "@/lib/api";
import { toFlowGraph } from "@/lib/topology";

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
  const typeLabel =
    trigger.type === "cron"
      ? t("topology.trigger.cron")
      : trigger.type === "webhook"
        ? t("topology.trigger.webhook")
        : trigger.type === "manual"
          ? t("topology.trigger.manual")
          : trigger.type;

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
 * only orchestrates rendering. Clicking a node does nothing yet; the summary panel and the
 * "focus here" view are ticket 02.
 */
export function TopologyGraph({ topology }: { topology: Topology }) {
  const { t } = useI18n();
  const { nodes, edges } = useMemo(() => toFlowGraph(topology), [topology]);

  if (nodes.length === 0) {
    return (
      <p className="rounded-lg border border-dashed p-10 text-center text-sm text-muted-foreground">
        {t("topology.empty")}
      </p>
    );
  }

  return (
    <div>
      <div className="h-[70vh] w-full overflow-hidden rounded-lg border">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          fitView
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
