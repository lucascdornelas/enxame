/**
 * Turning the API's topology graph into what React Flow draws, and cutting it down to a
 * neighbourhood on request.
 *
 * Pure and free of JSX, for the reason `runs.ts` gives: the test runner reaches modules under
 * `src` without a renderer, and layout math is exactly the kind of logic worth keeping
 * testable that way. `topology-graph.tsx` orchestrates UI state (which node is selected, which
 * view is showing) and calls into this module for everything about the shape of the graph;
 * it holds no transformation logic of its own.
 */

import dagre from "@dagrejs/dagre";
import { getNodesBounds, getViewportForBounds, type Edge, type Node } from "@xyflow/react";
import type { CSSProperties } from "react";

import type { Translate } from "../i18n/errors";
import type { Topology, TopologyEdge, TopologyNode } from "./api";

/** A React Flow node whose `data` is the agent or trigger it draws, and `type` is its kind —
 * which is what selects the custom node component in `topology-graph.tsx`. */
export type FlowNode = Node<TopologyNode> & { type: TopologyNode["kind"] };

/** A React Flow edge carrying the API edge it was built from, for the component to style and
 * label from without having to re-derive `kind` from the id. */
export type FlowEdge = Edge<TopologyEdge>;

export type FlowGraph = { nodes: FlowNode[]; edges: FlowEdge[] };

/**
 * An id for a React Flow edge, built from its endpoints and its kind rather than from the API
 * (which names none). Two agents can be connected by both a delegation and a chaining edge at
 * once — a coordinator that also chains to a former subagent — and an id built from the
 * endpoints alone would collide, which React Flow resolves by silently dropping one of them.
 */
function edgeId(edge: TopologyEdge): string {
  return `${edge.kind}:${edge.from_id}:${edge.to_id}`;
}

/**
 * How an edge is drawn: dashed for chaining (User Story 4 — it reads apart from delegation at
 * a glance, a cue that survives a screenshot or a colour-blind reader where colour alone would
 * not), and faded when the underlying trigger is disabled (User Story 14 — a chaining edge has
 * no node of its own to show that on, unlike a trigger's disabled badge).
 *
 * `undefined` rather than `{}` for the ordinary case (enabled, non-chaining), so a caller
 * asking whether an edge carries a dash pattern gets `undefined`, not an empty object that
 * happens to have none.
 */
function edgeStyle(edge: TopologyEdge): CSSProperties | undefined {
  const style: CSSProperties = {};
  if (edge.kind === "chaining") style.strokeDasharray = "6 4";
  if (!edge.enabled) style.opacity = 0.35;
  return Object.keys(style).length > 0 ? style : undefined;
}

/**
 * The dictionary key for a trigger's type, or `null` when there is none.
 *
 * The same shape as `STEP_LABEL`/`stepLabel` in `runs.ts`: a copy of an enum that lives in
 * another repository in another language, so it can fall behind, and a type not in the map
 * must still be legible — the caller falls back to the raw string. `agent_completion` is
 * deliberately absent: it never reaches a `TopologyTriggerNode` at all (ticket 01 folds it
 * into a `chaining` edge instead), so there is no node to label with it.
 */
const TRIGGER_TYPE_LABEL: Record<string, string> = {
  cron: "topology.trigger.cron",
  webhook: "topology.trigger.webhook",
  manual: "topology.trigger.manual",
};

export function triggerTypeLabel(type: string): string | null {
  return TRIGGER_TYPE_LABEL[type] ?? null;
}

/**
 * A trigger's type, translated — the one expression every place that shows a trigger type
 * needs (`topology-graph.tsx`'s node card, and both the title and the body of
 * `topology-panel.tsx`), written once so the fallback rule for an unmapped type lives in one
 * place rather than three copies that can drift.
 */
export function sayTriggerType(t: Translate, type: string): string {
  return t((triggerTypeLabel(type) ?? type) as Parameters<Translate>[0]);
}

/**
 * Nominal width per node kind, matching each custom node component's own rendered width in
 * `topology-graph.tsx` (`AgentNode` is `w-[220px]`, `TriggerNode` is `w-[170px]`). Dagre needs
 * this to keep layers from overlapping, and `minZoomFor` below needs it to measure the graph
 * it actually draws rather than a single guess shared by both kinds.
 */
const NODE_WIDTH: Record<TopologyNode["kind"], number> = { agent: 220, trigger: 170 };

/** Nominal height, shared across kinds: unlike width it mainly affects rank spacing, and the
 * two cards' real heights are close enough that splitting this by kind would not change the
 * layout or the bounds calculation in any way that matters. */
const NODE_HEIGHT = 72;

/**
 * The graph laid out in layers, top to bottom, via dagre.
 *
 * Computed fresh on every call and never persisted (no saved node position in this phase):
 * dagre is deterministic for a given graph, so recomputing on every load is what "the layout
 * calculates itself, no configuration" (User Story 12) actually means in practice.
 */
export function toFlowGraph(topology: Topology): FlowGraph {
  const layout = new dagre.graphlib.Graph();
  layout.setDefaultEdgeLabel(() => ({}));
  layout.setGraph({ rankdir: "TB", nodesep: 48, ranksep: 96 });

  for (const node of topology.nodes) {
    layout.setNode(node.id, { width: NODE_WIDTH[node.kind], height: NODE_HEIGHT });
  }
  for (const edge of topology.edges) {
    // A trigger's edge and a delegation both orient the graph the same way — cause above
    // effect — so one call handles every kind without asking which this is.
    layout.setEdge(edge.from_id, edge.to_id);
  }
  dagre.layout(layout);

  const nodes: FlowNode[] = topology.nodes.map((node) => {
    const at = layout.node(node.id);
    const width = NODE_WIDTH[node.kind];
    return {
      id: node.id,
      // dagre positions a node by its center; React Flow positions by its top-left corner.
      position: { x: at.x - width / 2, y: at.y - NODE_HEIGHT / 2 },
      data: node,
      type: node.kind,
      // A size hint for the first render only (React Flow switches to the real measured size
      // once mounted) — but it is also what `getNodesBounds` reads for a node nothing has
      // ever rendered, which is every node `minZoomFor` sees. `width`/`height` instead would
      // become an inline style on the node's wrapper, fighting the custom components' own
      // Tailwind sizing; `initialWidth`/`initialHeight` only ever inform a calculation.
      initialWidth: width,
      initialHeight: NODE_HEIGHT,
    };
  });

  const edges: FlowEdge[] = topology.edges.map((edge) => ({
    id: edgeId(edge),
    source: edge.from_id,
    target: edge.to_id,
    style: edgeStyle(edge),
    data: edge,
  }));

  return { nodes, edges };
}

/**
 * A conservative stand-in for the container's real width and height.
 *
 * This module has no way to measure the actual `<ReactFlow>` container, which is responsive,
 * narrower still with the summary panel open beside it, and shorter still on a small window —
 * so the floor below is deliberately computed against a small assumed viewport rather than a
 * generous one. There is no real trade-off in erring low: this value only ever lowers the
 * floor `fitView` is allowed to reach, never the zoom it actually picks (`fitView` measures the
 * real container itself, at the moment it runs), so an underestimate costs nothing beyond
 * permitting a little more zoom-out than strictly necessary — while an overestimate would leave
 * `fitView` clamped again the moment a real container turned out smaller than assumed.
 */
const REFERENCE_VIEWPORT = 300;

/** However small the computed floor gets, the graph never needs to shrink past this to be
 * reachable — and a floor of exactly zero would make "zoom out" a no-op forever. */
const ABSOLUTE_MIN_ZOOM = 0.01;

/**
 * How far this graph may be zoomed out, computed from its own bounding box rather than
 * React Flow's flat default of `0.5`.
 *
 * That default is what silently stranded most of a topology outside the initial view the
 * moment the swarm grew past a couple of dozen unconnected agents: `fitView` cannot go below
 * the component's `minZoom`, so on a graph too wide to fit at `0.5` it clamps there instead —
 * showing a narrow slice with no indication that anything, agents or triggers alike, exists
 * outside it. User Story 13 asks for comfortable zoom and pan "as the number of agents grows",
 * and a fixed floor is a promise that breaks again at whatever size was not tested; deriving it
 * from the graph's own extent is what keeps it true at any size.
 *
 * A graph small enough to fit at the library's own default keeps exactly that default — this
 * only ever lowers the floor, never raises it.
 */
export function minZoomFor(graph: FlowGraph): number {
  if (graph.nodes.length === 0) return 0.5;

  // The library's own bounds and fit-to-viewport math, not a hand-rolled version of it: a
  // `Math.max(...nodes.map(...))` spread throws once a graph is large enough to blow the call
  // stack, and re-deriving `getViewportForBounds`'s zoom formula here would silently drift from
  // whatever padding `fitView` itself defaults to (10%, at the time of writing) the moment
  // either one changed without the other. `minZoom: 0, maxZoom: Infinity` asks for the zoom
  // `fitView` would actually need, unclamped — the one clamp that matters happens below, against
  // the library's own default and the absolute floor, in the one place that can see both.
  const bounds = getNodesBounds(graph.nodes);
  const { zoom } = getViewportForBounds(bounds, REFERENCE_VIEWPORT, REFERENCE_VIEWPORT, 0, Infinity, 0.1);
  return Math.min(0.5, Math.max(ABSOLUTE_MIN_ZOOM, zoom));
}

/**
 * The focused node and its direct neighbours only — what the "focus here" button asks for
 * (User Story 10) — laid out as if that subset were the whole graph (ticket 03).
 *
 * A node with no neighbours returns just itself, which is the base case rather than a special
 * one: a fully disconnected agent (User Story 7) still has to answer "focus here" with
 * something to show.
 *
 * The layout is recomputed rather than sliced out of `graph`'s own positions: a node three
 * layers deep in a graph of two hundred agents is still three layers deep once everything but
 * its one neighbour is hidden, which draws the two of them far apart for no reason anyone
 * looking at a "focused" view would expect. Re-running `toFlowGraph` on just the subset is
 * what makes "focus here" show the same tidy two-node layout it would if that neighbourhood
 * were the only thing ever registered.
 */
export function focusNeighborhood(graph: FlowGraph, nodeId: string): FlowGraph {
  const neighborIds = new Set<string>([nodeId]);
  const edges = graph.edges.filter((edge) => {
    if (edge.source === nodeId) {
      neighborIds.add(edge.target);
      return true;
    }
    if (edge.target === nodeId) {
      neighborIds.add(edge.source);
      return true;
    }
    return false;
  });
  const nodes = graph.nodes.filter((node) => neighborIds.has(node.id));

  // Rebuilt from each node's and edge's own `data` — the API shape `toFlowGraph` expects —
  // rather than kept as `FlowNode`/`FlowEdge`, whose positions and styles belong to the view
  // being replaced.
  return toFlowGraph({
    nodes: nodes.map((node) => node.data),
    // Set in `toFlowGraph` on every edge it builds, so this is never actually absent; the
    // assertion is narrower than the library's own `Edge<T>["data"]: T | undefined`.
    edges: edges.map((edge) => edge.data!),
  });
}
