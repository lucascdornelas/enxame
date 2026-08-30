/**
 * `lib/topology.ts`'s behaviour, without a renderer.
 *
 * The positions dagre computes are asserted on relatively — which layer a node lands in, not
 * its exact pixels — because a pixel value is dagre's implementation detail, and pinning it
 * would break this suite on a version bump that changed nothing anyone asked for.
 */

import { describe, expect, test } from "vitest";

import type { Topology, TopologyEdge, TopologyNode } from "./api";
import { focusNeighborhood, toFlowGraph } from "./topology";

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
});
