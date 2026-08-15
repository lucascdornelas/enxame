import { describe, expect, it } from "vitest";

import type { Agent, Trigger } from "./api";
import { chainEdges, findChainCycles, type ChainEdge } from "./chains";

function agent(id: string, name: string): Agent {
  return {
    id,
    name,
    objective: "do something",
    guidance: null,
    provider: "google",
    model: "gemini-2.5-pro",
    max_iterations: 15,
    status: "active",
    paused_reason: null,
    monthly_cap_cents: null,
    month_to_date_cents: null,
    tool_ids: [],
    memory_enabled: true,
    memory_summary: null,
    memory_summary_runs: 0,
    memory_updated_at: null,
    subagents: [],
    created_at: "2026-08-13T00:00:00Z",
  };
}

function link(id: string, from: string, to: string, enabled = true): Trigger {
  return {
    id,
    name: `link ${id}`,
    type: "agent_completion",
    agent_id: to,
    input_template: "{{ source.output }}",
    cron_expression: null,
    timezone: null,
    source_agent_id: from,
    on_status: ["succeeded"],
    enabled,
    has_webhook_token: false,
    next_run_at: null,
    last_run_at: null,
    created_at: "2026-08-13T00:00:00Z",
  };
}

function edge(from: string, to: string, enabled = true): ChainEdge {
  return { triggerId: `${from}-${to}`, from, to, onStatus: ["succeeded"], enabled };
}

describe("chainEdges", () => {
  const agents = [agent("a1", "collector"), agent("a2", "notifier")];

  it("names the agents at both ends", () => {
    const [built] = chainEdges([link("t1", "a1", "a2")], agents);

    expect(built.from).toBe("collector");
    expect(built.to).toBe("notifier");
  });

  it("ignores every other kind of trigger", () => {
    const cron = { ...link("t1", "a1", "a2"), type: "cron" as const };

    expect(chainEdges([cron], agents)).toEqual([]);
  });

  it("keeps a disabled link rather than hiding it", () => {
    // A link switched off is still a link somebody intends to switch on. Hiding it means the
    // loop it closes appears only once it is enabled, which is the moment it stops being a
    // warning.
    const [built] = chainEdges([link("t1", "a1", "a2", false)], agents);

    expect(built.enabled).toBe(false);
  });

  it("falls back to the id for an agent it cannot name", () => {
    const [built] = chainEdges([link("t1", "a9", "a2")], agents);

    expect(built.from).toBe("a9");
  });
});

describe("findChainCycles", () => {
  it("finds nothing in a chain that goes one way", () => {
    expect(findChainCycles([edge("a", "b"), edge("b", "c")])).toEqual([]);
  });

  it("names the agents a loop passes through", () => {
    // "There is a loop somewhere" is not something anybody can act on. The path is the whole
    // value of detecting it.
    const [cycle] = findChainCycles([edge("a", "b"), edge("b", "c"), edge("c", "a")]);

    expect(cycle).toContain("a → b → c → a");
  });

  it("reports one loop once however many ways round it is reachable", () => {
    expect(findChainCycles([edge("a", "b"), edge("b", "a")])).toHaveLength(1);
  });

  it("finds an agent that triggers itself", () => {
    const [cycle] = findChainCycles([edge("a", "a")]);

    expect(cycle).toBe("a → a");
  });

  it("finds a loop that hangs off a straight chain", () => {
    // The walk is bounded by the path rather than by a visited set for exactly this: `c` is
    // reachable from `a` and from the loop, and a visited set would mark it on the first
    // route and never look at the second.
    const cycles = findChainCycles([
      edge("a", "b"),
      edge("b", "c"),
      edge("c", "d"),
      edge("d", "c"),
    ]);

    expect(cycles).toHaveLength(1);
    expect(cycles[0]).toContain("c → d → c");
  });

  it("finds two independent loops separately", () => {
    expect(
      findChainCycles([edge("a", "b"), edge("b", "a"), edge("x", "y"), edge("y", "x")]),
    ).toHaveLength(2);
  });
});
