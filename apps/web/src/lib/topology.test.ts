/**
 * `lib/topology.ts`'s behaviour, without a renderer.
 *
 * The positions dagre computes are asserted on relatively — which layer a node lands in, not
 * its exact pixels — because a pixel value is dagre's implementation detail, and pinning it
 * would break this suite on a version bump that changed nothing anyone asked for.
 */

import { describe, expect, test } from "vitest";

import type { Topology, TopologyEdge, TopologyNode } from "./api";
import {
  focusNeighborhood,
  minZoomFor,
  sayTriggerType,
  toFlowGraph,
  triggerTypeLabel,
} from "./topology";

/** A stub translator: renders a key as itself, with any `{name}` placeholder filled in — just
 * enough to tell which key was asked for without pulling in the real dictionary. */
function stubT(key: string): string {
  return key;
}

function agentNode(id: string, overrides: Partial<TopologyNode> = {}): TopologyNode {
  return {
    kind: "agent",
    id,
    name: id,
    status: "active",
    provider: "anthropic",
    model: "claude-opus-5",
    tool_count: 0,
    knowledge_base_count: 0,
    subagent_count: 0,
    ...overrides,
  } as TopologyNode;
}

function triggerNode(id: string, overrides: Partial<TopologyNode> = {}): TopologyNode {
  return {
    kind: "trigger",
    id,
    type: "cron",
    enabled: true,
    cron_expression: "0 8 * * *",
    ...overrides,
  } as TopologyNode;
}

function edge(
  from_id: string,
  to_id: string,
  kind: TopologyEdge["kind"],
  overrides: Partial<TopologyEdge> = {},
): TopologyEdge {
  return { from_id, to_id, kind, enabled: true, ...overrides };
}

describe("laying out the graph", () => {
  test("every node and edge round-trips into React Flow's shape", () => {
    const topology: Topology = {
      nodes: [agentNode("a"), agentNode("b")],
      edges: [edge("a", "b", "delegation")],
    };

    const graph = toFlowGraph(topology);

    expect(graph.nodes.map((n) => n.id).sort()).toEqual(["a", "b"]);
    const [flowEdge] = graph.edges;
    expect(flowEdge.source).toBe("a");
    expect(flowEdge.target).toBe("b");
  });

  test("a trigger pointing at an agent is placed in an earlier layer", () => {
    const topology: Topology = {
      nodes: [triggerNode("t"), agentNode("a")],
      edges: [edge("t", "a", "trigger")],
    };

    const graph = toFlowGraph(topology);
    const trigger = graph.nodes.find((n) => n.id === "t")!;
    const agent = graph.nodes.find((n) => n.id === "a")!;

    expect(trigger.position.y).toBeLessThan(agent.position.y);
  });

  test("delegation and chaining edges are styled apart", () => {
    const topology: Topology = {
      nodes: [agentNode("a"), agentNode("b"), agentNode("c")],
      edges: [edge("a", "b", "delegation"), edge("b", "c", "chaining")],
    };

    const graph = toFlowGraph(topology);
    const delegation = graph.edges.find((e) => e.data?.kind === "delegation")!;
    const chaining = graph.edges.find((e) => e.data?.kind === "chaining")!;

    expect(delegation.style?.strokeDasharray).toBeUndefined();
    expect(chaining.style?.strokeDasharray).toBeDefined();
  });

  test("a disabled chaining edge is faded", () => {
    // User Story 14: a chaining edge has no node of its own to show a disabled trigger on, so
    // the edge itself has to look different.
    const topology: Topology = {
      nodes: [agentNode("a"), agentNode("b")],
      edges: [edge("a", "b", "chaining", { enabled: false })],
    };

    const graph = toFlowGraph(topology);

    expect(graph.edges[0].style?.opacity).toBeLessThan(1);
  });

  test("an enabled edge of any kind is not faded", () => {
    const topology: Topology = {
      nodes: [agentNode("a"), agentNode("b")],
      edges: [edge("a", "b", "chaining", { enabled: true })],
    };

    const graph = toFlowGraph(topology);

    expect(graph.edges[0].style?.opacity).toBeUndefined();
  });

  test("two edges between the same pair of nodes get distinct ids", () => {
    // A coordinator that also chains to a former subagent: both relations exist at once, and
    // a shared id would make React Flow silently drop one of the two.
    const topology: Topology = {
      nodes: [agentNode("a"), agentNode("b")],
      edges: [edge("a", "b", "delegation"), edge("a", "b", "chaining")],
    };

    const graph = toFlowGraph(topology);

    expect(new Set(graph.edges.map((e) => e.id)).size).toBe(2);
  });

  test("an agent with no edges still gets a node and a finite position", () => {
    const topology: Topology = { nodes: [agentNode("solo")], edges: [] };

    const graph = toFlowGraph(topology);

    expect(graph.nodes).toHaveLength(1);
    expect(Number.isFinite(graph.nodes[0].position.x)).toBe(true);
    expect(Number.isFinite(graph.nodes[0].position.y)).toBe(true);
  });
});

/** `count` agents with no edges among them at all, which is the shape that pushes a graph
 * widest: every one lands on dagre's single top rank, side by side, rather than stacked into
 * layers. */
function wideTopology(count: number): Topology {
  return {
    nodes: Array.from({ length: count }, (_, i) => agentNode(`agent-${i}`)),
    edges: [],
  };
}

describe("choosing how far a graph may be zoomed out", () => {
  test("a small graph keeps the library's own default floor", () => {
    const graph = toFlowGraph(wideTopology(2));

    expect(minZoomFor(graph)).toBe(0.5);
  });

  test("a graph too wide for the default floor gets a lower one", () => {
    // Three hundred unconnected agents (a real shape this dev database has accumulated from
    // running the test suite repeatedly) all land on one rank, tens of thousands of pixels
    // wide — nowhere near fitting at zoom 0.5, which is what silently stranded most of the
    // graph, triggers included, outside the initial view before this fix.
    const graph = toFlowGraph(wideTopology(300));

    expect(minZoomFor(graph)).toBeLessThan(0.1);
  });

  test("the floor never goes below the absolute minimum, however large the graph", () => {
    const graph = toFlowGraph(wideTopology(5000));

    expect(minZoomFor(graph)).toBeGreaterThanOrEqual(0.01);
  });

  test("an empty graph does not divide by zero", () => {
    const graph = toFlowGraph({ nodes: [], edges: [] });

    expect(Number.isFinite(minZoomFor(graph))).toBe(true);
  });
});

describe("labelling a trigger's type", () => {
  test("every type the API sends resolves to a dictionary key", () => {
    expect(triggerTypeLabel("cron")).toBe("topology.trigger.cron");
    expect(triggerTypeLabel("webhook")).toBe("topology.trigger.webhook");
    expect(triggerTypeLabel("manual")).toBe("topology.trigger.manual");
  });

  test("a type outside the map has no key, not a guess", () => {
    // `agent_completion` never actually reaches a `TopologyTriggerNode` — the API folds it
    // into a chaining edge instead (ticket 01) — but the map is a copy of an enum defined in
    // another repository in another language, like `STEP_LABEL` in `runs.ts`, and it can fall
    // behind. The caller has to be able to fall back to the raw string rather than a blank.
    expect(triggerTypeLabel("agent_completion")).toBeNull();
  });

  test("sayTriggerType asks the translator for the mapped key", () => {
    expect(sayTriggerType(stubT, "webhook")).toBe("topology.trigger.webhook");
  });

  test("sayTriggerType falls back to the raw type when it is not mapped", () => {
    expect(sayTriggerType(stubT, "agent_completion")).toBe("agent_completion");
  });
});

describe("focusing on a neighbourhood", () => {
  test("a node with neighbours keeps only itself and them", () => {
    const topology: Topology = {
      nodes: [agentNode("a"), agentNode("b"), agentNode("c")],
      edges: [edge("a", "b", "delegation"), edge("b", "c", "delegation")],
    };
    const graph = toFlowGraph(topology);

    const focused = focusNeighborhood(graph, "b");

    expect(focused.nodes.map((n) => n.id).sort()).toEqual(["a", "b", "c"]);
    expect(focused.edges).toHaveLength(2);
  });

  test("a node with no neighbours returns just itself", () => {
    const topology: Topology = { nodes: [agentNode("solo"), agentNode("other")], edges: [] };
    const graph = toFlowGraph(topology);

    const focused = focusNeighborhood(graph, "solo");

    expect(focused.nodes.map((n) => n.id)).toEqual(["solo"]);
    expect(focused.edges).toEqual([]);
  });

  test("an incoming edge counts as a neighbour too", () => {
    const topology: Topology = {
      nodes: [agentNode("a"), agentNode("b")],
      edges: [edge("a", "b", "trigger")],
    };
    const graph = toFlowGraph(topology);

    const focused = focusNeighborhood(graph, "b");

    expect(focused.nodes.map((n) => n.id).sort()).toEqual(["a", "b"]);
  });

  test("an edge between two other neighbours of the focused node is dropped", () => {
    // Focusing is direct neighbours only, not the whole reachable set: a is b's neighbour
    // and c is b's neighbour, but the a-c edge does not touch b and must not survive.
    const topology: Topology = {
      nodes: [agentNode("a"), agentNode("b"), agentNode("c")],
      edges: [
        edge("a", "b", "delegation"),
        edge("b", "c", "delegation"),
        edge("a", "c", "chaining"),
      ],
    };
    const graph = toFlowGraph(topology);

    const focused = focusNeighborhood(graph, "b");

    expect(focused.edges.map((e) => e.data?.kind).sort()).toEqual(["delegation", "delegation"]);
  });

  test("the layout is recomputed for the subset, not reused from the full graph", () => {
    // Ticket 03: a chain of unrelated nodes pushes "b" into a deep layer of the full graph.
    // Focusing on "b" and its one neighbour "a" must lay those two out as if they were the
    // whole graph — one layer apart — not keep "b" stranded at its old, now-meaningless depth.
    const topology: Topology = {
      nodes: [
        agentNode("far1"),
        agentNode("far2"),
        agentNode("far3"),
        agentNode("a"),
        agentNode("b"),
      ],
      edges: [
        edge("far1", "far2", "delegation"),
        edge("far2", "far3", "delegation"),
        edge("a", "b", "delegation"),
      ],
    };
    const graph = toFlowGraph(topology);

    const focused = focusNeighborhood(graph, "b");
    const directly = toFlowGraph({
      nodes: [agentNode("a"), agentNode("b")],
      edges: [edge("a", "b", "delegation")],
    });

    const positionOf = (g: typeof focused, id: string) => g.nodes.find((n) => n.id === id)!.position;
    expect(positionOf(focused, "a")).toEqual(positionOf(directly, "a"));
    expect(positionOf(focused, "b")).toEqual(positionOf(directly, "b"));
  });

  test("focusing on an isolated node still produces a finite position", () => {
    const topology: Topology = { nodes: [agentNode("solo"), agentNode("other")], edges: [] };
    const graph = toFlowGraph(topology);

    const focused = focusNeighborhood(graph, "solo");

    expect(Number.isFinite(focused.nodes[0].position.x)).toBe(true);
    expect(Number.isFinite(focused.nodes[0].position.y)).toBe(true);
  });
});
