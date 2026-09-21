/**
 * Solution Architect domain helpers and Blueprint YAML-to-Topology parser.
 *
 * Converts raw Blueprint YAML into the Topology format understood by React Flow
 * and the platform's topology visualization engine.
 */

import YAML from "yaml";

import type { Topology, TopologyEdge, TopologyNode } from "./api";

interface BlueprintDelegate {
  alias?: string;
  agent?: string;
}

interface BlueprintAgent {
  name: string;
  provider?: string;
  model?: string | Record<string, unknown>;
  tools?: string[];
  knowledge_bases?: string[];
  delegates?: BlueprintDelegate[];
}

interface BlueprintTrigger {
  name: string;
  type: string;
  agent?: string;
  source_agent?: string;
  cron_expression?: string;
  enabled?: boolean;
}

interface ParsedBlueprint {
  agents?: BlueprintAgent[];
  triggers?: BlueprintTrigger[];
}

/**
 * Parses a Blueprint YAML definition into a Topology representation in memory.
 *
 * Each agent becomes a `TopologyAgentNode`. External triggers (webhook, cron, manual)
 * become `TopologyTriggerNode` with a directed trigger edge to the target agent.
 * Chaining triggers (`agent_completion`) become direct chaining edges between source
 * and target agents. Subagent delegations become delegation edges.
 */
export function blueprintToTopology(yamlText: string): Topology {
  if (!yamlText || !yamlText.trim()) {
    return { nodes: [], edges: [] };
  }

  let parsed: unknown;
  try {
    parsed = YAML.parse(yamlText);
  } catch {
    return { nodes: [], edges: [] };
  }

  if (!parsed || typeof parsed !== "object") {
    return { nodes: [], edges: [] };
  }

  const blueprint = parsed as ParsedBlueprint;
  const rawAgents = Array.isArray(blueprint.agents) ? blueprint.agents : [];
  const rawTriggers = Array.isArray(blueprint.triggers) ? blueprint.triggers : [];

  const nodes: TopologyNode[] = [];
  const edges: TopologyEdge[] = [];

  // 1. Process agents
  for (const agent of rawAgents) {
    if (!agent || typeof agent.name !== "string" || !agent.name.trim()) continue;

    const tools = Array.isArray(agent.tools) ? agent.tools : [];
    const knowledgeBases = Array.isArray(agent.knowledge_bases) ? agent.knowledge_bases : [];
    const delegates = Array.isArray(agent.delegates) ? agent.delegates : [];

    let modelName = "gemini-3.6-flash";
    let providerName = agent.provider || "google";
    if (typeof agent.model === "string" && agent.model.trim()) {
      modelName = agent.model.trim();
    } else if (agent.model && typeof agent.model === "object") {
      const modelObj = agent.model as Record<string, unknown>;
      if (typeof modelObj.model === "string" && modelObj.model.trim()) {
        modelName = modelObj.model.trim();
      }
      if (typeof modelObj.provider === "string" && modelObj.provider.trim()) {
        providerName = modelObj.provider.trim();
      }
    }

    nodes.push({
      kind: "agent",
      id: agent.name,
      name: agent.name,
      status: "active",
      provider: providerName,
      model: modelName,
      tool_count: tools.length,
      knowledge_base_count: knowledgeBases.length,
      subagent_count: delegates.length,
    });

    for (const delegate of delegates) {
      if (delegate && typeof delegate.agent === "string" && delegate.agent.trim()) {
        edges.push({
          from_id: agent.name,
          to_id: delegate.agent,
          kind: "delegation",
          enabled: true,
        });
      }
    }
  }

  // 2. Process triggers
  for (const trigger of rawTriggers) {
    if (!trigger || typeof trigger.name !== "string" || !trigger.name.trim()) continue;

    const isEnabled = trigger.enabled !== false;

    if (trigger.type === "agent_completion") {
      // Chaining trigger between source and target agents
      if (trigger.source_agent && trigger.agent) {
        edges.push({
          from_id: trigger.source_agent,
          to_id: trigger.agent,
          kind: "chaining",
          enabled: isEnabled,
        });
      }
    } else {
      // External trigger node
      nodes.push({
        kind: "trigger",
        id: trigger.name,
        type: trigger.type || "webhook",
        enabled: isEnabled,
        cron_expression: trigger.type === "cron" ? trigger.cron_expression ?? null : null,
      });

      if (trigger.agent) {
        edges.push({
          from_id: trigger.name,
          to_id: trigger.agent,
          kind: "trigger",
          enabled: isEnabled,
        });
      }
    }
  }

  return { nodes, edges };
}

export type DetectedVariable = {
  name: string;
  description?: string;
  default?: string;
  required: boolean;
  secret: boolean;
};

/**
 * Extracts declared variables and discovered ${VAR} placeholders from Blueprint YAML.
 */
export function extractVariablesFromYaml(yamlText: string): DetectedVariable[] {
  if (!yamlText || !yamlText.trim()) return [];
  const varsMap = new Map<string, DetectedVariable>();
  let match: RegExpExecArray | null;

  let parsedSuccess = false;
  // 1. Try structured parse first
  try {
    const parsed = YAML.parse(yamlText);
    if (
      parsed &&
      typeof parsed === "object" &&
      Array.isArray((parsed as { variables?: unknown[] }).variables)
    ) {
      parsedSuccess = true;
      for (const item of (parsed as { variables: unknown[] }).variables) {
        if (item && typeof item === "object") {
          const varObj = item as Record<string, unknown>;
          const name = typeof varObj.name === "string" ? varObj.name.trim() : "";
          if (!name) continue;
          varsMap.set(name, {
            name,
            description:
              typeof varObj.description === "string" ? varObj.description.trim() : undefined,
            default:
              varObj.default !== undefined && varObj.default !== null
                ? String(varObj.default).trim()
                : undefined,
            required: typeof varObj.required === "boolean" ? varObj.required : true,
            secret: typeof varObj.secret === "boolean" ? varObj.secret : false,
          });
        }
      }
    }
  } catch {
    // If strict YAML parsing fails, regex fallback below handles it
  }

  // 2. Regex fallback for declared variable blocks if structured parse didn't find variables
  if (!parsedSuccess) {
    const variablesSectionMatch = yamlText.match(
      /(?:^|\n)variables:\s*\n((?:[ \t]+[^\n]*(?:\n|$))+)/i,
    );
    const variablesSection = variablesSectionMatch ? variablesSectionMatch[1] : "";
    if (variablesSection) {
      const variableBlockRegex =
        /-\s+name:\s*["']?([A-Za-z0-9_]+)["']?([\s\S]*?)(?=(?:-\s+name:|\n[a-z_]+:|$))/g;
      while ((match = variableBlockRegex.exec(variablesSection)) !== null) {
        const varName = match[1];
        if (varsMap.has(varName)) continue;
        const block = match[2] || "";

        const descMatch = block.match(/description:\s*["']?([^"'\n\r]+)["']?/);
        const defaultMatch = block.match(/default:\s*["']?([^"'\n\r]+)["']?/);
        const requiredMatch = block.match(/required:\s*(true|false)/i);
        const secretMatch = block.match(/secret:\s*(true|false)/i);

        varsMap.set(varName, {
          name: varName,
          description: descMatch ? descMatch[1].trim() : undefined,
          default: defaultMatch ? defaultMatch[1].trim() : undefined,
          required: requiredMatch ? requiredMatch[1].toLowerCase() === "true" : true,
          secret: secretMatch ? secretMatch[1].toLowerCase() === "true" : false,
        });
      }
    }
  }

  // 3. Fallback: discover any ${VAR} placeholders that were not in the variables block
  const placeholderRegex = /\$\{([A-Za-z0-9_]+)\}/g;
  while ((match = placeholderRegex.exec(yamlText)) !== null) {
    const varName = match[1];
    if (!varsMap.has(varName)) {
      const isSecret = /token|secret|key|auth|password/i.test(varName);
      varsMap.set(varName, {
        name: varName,
        required: true,
        secret: isSecret,
      });
    }
  }

  return Array.from(varsMap.values());
}
