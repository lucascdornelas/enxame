import { describe, expect, it } from "vitest";

import { blueprintToTopology } from "./architect";

const SAMPLE_YAML = `
version: "3.0"
metadata:
  name: "Support Swarm"
  description: "Customer support with billing delegation"
agents:
  - name: "triage-agent"
    objective: "Triage inbound customer tickets"
    provider: "google"
    model: "gemini-3.5-flash"
    tools: ["search_faq", "crm_lookup"]
    knowledge_bases: ["product_docs"]
    delegates:
      - alias: "billing"
        task_hint: "Handles billing and refund disputes"
        agent: "billing-agent"
  - name: "billing-agent"
    objective: "Resolve billing issues"
    provider: "anthropic"
    model: "claude-haiku-4-5"
    tools: ["stripe_refund"]
triggers:
  - name: "whatsapp-inbound"
    type: "webhook"
    agent: "triage-agent"
  - name: "nightly-audit"
    type: "cron"
    cron_expression: "0 0 * * *"
    agent: "billing-agent"
  - name: "triage-to-billing-chain"
    type: "agent_completion"
    source_agent: "triage-agent"
    agent: "billing-agent"
`;

describe("blueprintToTopology", () => {
  it("returns empty topology for empty or whitespace yaml", () => {
    expect(blueprintToTopology("")).toEqual({ nodes: [], edges: [] });
    expect(blueprintToTopology("   \n  ")).toEqual({ nodes: [], edges: [] });
  });

  it("returns empty topology for invalid yaml or non-object content", () => {
    expect(blueprintToTopology("invalid: [yaml: broken")).toEqual({ nodes: [], edges: [] });
    expect(blueprintToTopology("just a plain string")).toEqual({ nodes: [], edges: [] });
  });

  it("converts a valid Blueprint YAML into agents, triggers, and edges", () => {
    const topology = blueprintToTopology(SAMPLE_YAML);

    // Nodes
    expect(topology.nodes).toHaveLength(4); // 2 agents + 2 triggers (chaining trigger becomes an edge, not a node)

    const triageNode = topology.nodes.find((n) => n.id === "triage-agent");
    expect(triageNode).toBeDefined();
    expect(triageNode?.kind).toBe("agent");
    if (triageNode?.kind === "agent") {
      expect(triageNode.name).toBe("triage-agent");
      expect(triageNode.provider).toBe("google");
      expect(triageNode.model).toBe("gemini-3.5-flash");
      expect(triageNode.tool_count).toBe(2);
      expect(triageNode.knowledge_base_count).toBe(1);
      expect(triageNode.subagent_count).toBe(1);
    }

    const billingNode = topology.nodes.find((n) => n.id === "billing-agent");
    expect(billingNode).toBeDefined();
    expect(billingNode?.kind).toBe("agent");
    if (billingNode?.kind === "agent") {
      expect(billingNode.name).toBe("billing-agent");
      expect(billingNode.provider).toBe("anthropic");
      expect(billingNode.model).toBe("claude-haiku-4-5");
      expect(billingNode.tool_count).toBe(1);
      expect(billingNode.knowledge_base_count).toBe(0);
      expect(billingNode.subagent_count).toBe(0);
    }

    const waTrigger = topology.nodes.find((n) => n.id === "whatsapp-inbound");
    expect(waTrigger).toBeDefined();
    expect(waTrigger?.kind).toBe("trigger");
    if (waTrigger?.kind === "trigger") {
      expect(waTrigger.type).toBe("webhook");
      expect(waTrigger.cron_expression).toBeNull();
    }

    const cronTrigger = topology.nodes.find((n) => n.id === "nightly-audit");
    expect(cronTrigger).toBeDefined();
    expect(cronTrigger?.kind).toBe("trigger");
    if (cronTrigger?.kind === "trigger") {
      expect(cronTrigger.type).toBe("cron");
      expect(cronTrigger.cron_expression).toBe("0 0 * * *");
    }

    // Edges
    expect(topology.edges).toHaveLength(4);

    // 1. Delegation edge
    const delegationEdge = topology.edges.find((e) => e.kind === "delegation");
    expect(delegationEdge).toEqual({
      from_id: "triage-agent",
      to_id: "billing-agent",
      kind: "delegation",
      enabled: true,
    });

    // 2. Webhook trigger edge
    const waEdge = topology.edges.find((e) => e.from_id === "whatsapp-inbound");
    expect(waEdge).toEqual({
      from_id: "whatsapp-inbound",
      to_id: "triage-agent",
      kind: "trigger",
      enabled: true,
    });

    // 3. Cron trigger edge
    const cronEdge = topology.edges.find((e) => e.from_id === "nightly-audit");
    expect(cronEdge).toEqual({
      from_id: "nightly-audit",
      to_id: "billing-agent",
      kind: "trigger",
      enabled: true,
    });

    // 4. Chaining edge
    const chainingEdge = topology.edges.find((e) => e.kind === "chaining");
    expect(chainingEdge).toEqual({
      from_id: "triage-agent",
      to_id: "billing-agent",
      kind: "chaining",
      enabled: true,
    });
  });
});
