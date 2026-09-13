/**
 * What stands between what an operator typed and what the API client sends.
 *
 * Two different things stop a submission and they are not the same news. A brace missing
 * from the JSON Schema box is something to fix in the box below the message; a 409 is the
 * server saying no to a form that was written correctly. The drafted forms reported both
 * from one `catch`, because `JSON.parse` was called inside the same `try` as the request —
 * so "you typed this wrong" and "the server refused this" arrived through the same channel,
 * worded the same way, and the operator was left to guess which had happened.
 *
 * Hence the shape here: a failure is a value carrying its `source` before it is a sentence,
 * the parsing happens in a pure function that runs *before* any request can be made, and
 * the sentence is composed in one place rather than in each form — three forms wording the
 * same refusal three ways is the other half of the same problem.
 *
 * This module is also where the forms' behaviour lives, rather than in the components that
 * render them. Not for tidiness: the test runner is configured for plain modules under
 * `src`, so logic reachable without a renderer is logic that gets tested, and the
 * alternative — pulling in a DOM environment and a rendering library to reach a handful of
 * pure functions through a form element — buys assertions about markup that no one asked
 * for. What is left in the components is the part that would only ever be asserted by
 * rendering it anyway: which of the two answers below the agent form shows is decided here,
 * how it is worded and where it sits is not.
 */

import {
  ApiError,
  type Provider,
  type ProviderCatalogue,
  type ToolCreate,
  type Trigger,
  type TriggerCreate,
  type TriggerType,
} from "./api";

/**
 * What is wrong with a field, as data rather than as a sentence.
 *
 * This module composes no English. It used to, and that was fine while there was one
 * language: `problem: "is required for a schedule"` went straight to the screen. With two it
 * cannot, and the fix is not to import a dictionary here — this file is pure, is tested
 * without a renderer, and is imported by both halves of the app. So a failure says *what*
 * is wrong and `i18n/errors.ts` says it in a language.
 *
 * `invalidJson` carries `detail` because V8 wrote it: the parser's complaint names the
 * position in the text, which is the only useful part of "this is not valid JSON" in a
 * forty-line schema, and no dictionary can translate a message it has never seen.
 */
export type FieldProblem =
  | { reason: "invalidJson"; detail: string }
  | { reason: "notAnObject"; found: string }
  | { reason: "required" }
  | { reason: "requiredObjective" }
  | { reason: "requiredExpression" }
  | { reason: "requiredCron" }
  | { reason: "requiredTimezone" }
  | { reason: "requiredSourceAgent" }
  | { reason: "requiredStatus" };

/**
 * Why a submission did not go through — and, the point of the type, whose problem it is.
 *
 * A server refusal carries `code` alongside the sentence: the API names conditions
 * (`api/errors.py`), the interface names them in the operator's language, and `detail` is
 * the English fallback for a condition nobody has translated yet. A transport failure has no
 * code because it never reached a server to be refused by one.
 */
export type Failure =
  | { source: "field"; field: string; problem: FieldProblem }
  | { source: "server"; status: number; detail: string; code?: string }
  | { source: "transport"; detail: string };

/** Sort a thrown value into a failure. `ApiError` is the only one that answered at all. */
export function failureFrom(error: unknown): Failure {
  if (error instanceof ApiError) {
    return { source: "server", status: error.status, detail: error.message, code: error.code };
  }
  // Everything else is the request never arriving — a dropped connection, a DNS failure,
  // the proxy route itself throwing. Deliberately not reported as a server refusal: there
  // is no status to show, and telling an operator the server rejected something it never
  // received sends them to edit a form that was fine.
  return { source: "transport", detail: error instanceof Error ? error.message : String(error) };
}

export type Parsed<T> = { ok: true; value: T } | { ok: false; failure: Failure };

/** What a JSON value turned out to be, as a token the dictionary has a word for. */
function jsonKind(value: unknown): string {
  if (value === null) return "null";
  if (Array.isArray(value)) return "array";
  return typeof value;
}

/**
 * A textarea holding JSON, as the object the API expects — or which field is wrong and why.
 *
 * The type check is not redundant with the API's. `JSON.parse("3")` succeeds, and sending
 * `input_schema: 3` earns a 422 that the operator then has to read as a server refusal
 * when the value never left the browser in a usable state. Rejecting it here keeps the
 * failure attached to the box that holds it.
 */
export function parseJsonObject(field: string, text: string): Parsed<Record<string, unknown>> {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch (error) {
    // The parser's own complaint is kept: it carries the position, which is the only part
    // of "this is not valid JSON" that helps in a forty-line schema.
    const detail = error instanceof Error ? error.message : String(error);
    return {
      ok: false,
      failure: { source: "field", field, problem: { reason: "invalidJson", detail } },
    };
  }
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return {
      ok: false,
      failure: { source: "field", field, problem: { reason: "notAnObject", found: jsonKind(value) } },
    };
  }
  return { ok: true, value: value as Record<string, unknown> };
}

/** The kinds of tool the form can register, which is every kind the API supports. */
export type ToolKind = "http" | "transform" | "mcp";

/**
 * A tool registration as the form holds it: every field a string, because every field is a box.
 *
 * One draft covering all kinds, like `TriggerDraft` covers three types, and for the same
 * reason — it is one form, and the operator picks a kind. What keeps that honest is
 * `toolFromDraft`, which reads only the fields the chosen kind uses and leaves the rest
 * untouched however they were last filled in.
 */
export type ToolDraft = {
  kind: ToolKind;
  name: string;
  description: string;
  /** `http` and `mcp`. A `transform`'s calling convention is generated by the platform. */
  inputSchema: string;
  /** `http` only: the JSON config box. */
  config: string;
  /** `transform` only: the JMESPath expression, typed as itself rather than inside JSON. */
  expression: string;
  /** `mcp` only: the remote SSE server endpoint URL. */
  mcpServerUrl?: string;
  /** `mcp` only: the remote tool name to call. */
  mcpToolName?: string;
  /** `mcp` only: optional authorization header (e.g. Bearer token). */
  mcpAuthHeader?: string;
  enabled: boolean;
};

/**
 * A stored tool as the boxes that would produce it.
 *
 * The inverse of `toolFromDraft`, and it exists so an edit form starts from what is actually
 * stored rather than from an example. The JSON is re-serialised with indentation because it
 * is going into a textarea a person reads; `config.expression` is lifted out for the same
 * reason it is a box of its own on the form — a `transform` is written as an expression, not
 * as JSON with one key.
 */
export function draftFromTool(tool: {
  kind: string;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  config: Record<string, unknown>;
  enabled: boolean;
}): ToolDraft {
  const kind: ToolKind =
    tool.kind === "transform" ? "transform" : tool.kind === "mcp" ? "mcp" : "http";
  const expression = tool.config.expression;
  return {
    kind,
    name: tool.name,
    description: tool.description,
    inputSchema: JSON.stringify(tool.input_schema, null, 2),
    config: JSON.stringify(tool.config, null, 2),
    expression: typeof expression === "string" ? expression : "",
    mcpServerUrl: typeof tool.config.server_url === "string" ? tool.config.server_url : "",
    mcpToolName: typeof tool.config.tool_name === "string" ? tool.config.tool_name : "",
    mcpAuthHeader: typeof tool.config.auth_header === "string" ? tool.config.auth_header : "",
    enabled: tool.enabled,
  };
}

/**
 * The draft as a request body, or the first field that stopped it.
 *
 * Pure, and that is the guarantee: there is no request in this function to make before the
 * parsing has happened. The names are trimmed because the API's pattern is
 * `^[a-z0-9_]{1,64}$`: a trailing space pasted with the name is a 422 about a regular
 * expression, for a mistake nothing on the screen shows.
 */
export function toolFromDraft(draft: ToolDraft): Parsed<ToolCreate> {
  const common = {
    name: draft.name.trim(),
    description: draft.description.trim(),
    enabled: draft.enabled,
  };

  if (draft.kind === "transform") {
    const expression = draft.expression.trim();
    if (expression === "") {
      return {
        ok: false,
        failure: { source: "field", field: "expression", problem: { reason: "requiredExpression" } },
      };
    }
    return { ok: true, value: { ...common, kind: "transform", config: { expression } } };
  }

  if (draft.kind === "mcp") {
    const serverUrl = draft.mcpServerUrl?.trim() || "";
    const toolName = draft.mcpToolName?.trim() || "";
    if (serverUrl === "") {
      return {
        ok: false,
        failure: { source: "field", field: "mcpServerUrl", problem: { reason: "required" } },
      };
    }
    if (toolName === "") {
      return {
        ok: false,
        failure: { source: "field", field: "mcpToolName", problem: { reason: "required" } },
      };
    }
    const inputSchema = parseJsonObject("input_schema", draft.inputSchema);
    if (!inputSchema.ok) return inputSchema;

    const mcpConfig: Record<string, unknown> = {
      server_url: serverUrl,
      tool_name: toolName,
      transport: "sse",
    };
    if (draft.mcpAuthHeader?.trim()) {
      mcpConfig.auth_header = draft.mcpAuthHeader.trim();
    }
    return {
      ok: true,
      value: {
        ...common,
        kind: "mcp",
        input_schema: inputSchema.value,
        config: mcpConfig,
      },
    };
  }

  const inputSchema = parseJsonObject("input_schema", draft.inputSchema);
  if (!inputSchema.ok) return inputSchema;
  const config = parseJsonObject("config", draft.config);
  if (!config.ok) return config;

  return {
    ok: true,
    value: {
      ...common,
      kind: "http",
      input_schema: inputSchema.value,
      config: config.value,
    },
  };
}

/**
 * A starting point for the test box: the schema's own property names, ready to be filled in.
 *
 * A tool is tested by whoever registered it, against a schema they wrote and can no longer
 * see once the form has been submitted, so an empty `{}` asks them to retype it from memory.
 * Values are typed rather than all-empty-string so that a number field does not arrive at
 * the executor as `""`, which the target service reports as its own error and which then
 * reads as the tool being broken.
 *
 * Written defensively though `validate_input_schema` refuses a stored schema this loose:
 * the value comes back from a database that a person can also write to.
 */
export function blankInputFor(inputSchema: Record<string, unknown>, kind?: string): string {
  // A transform is the one kind whose generated schema cannot be filled in wholesale. Its
  // two properties are *mutually exclusive*, so offering both is offering the one
  // combination the executor always refuses — and `source_step` can never work from this
  // page anyway, because the test route runs a tool with no run around it and there is no
  // history to point into. An array because that is the shape most expressions are written
  // against, and an empty one still proves the expression parses.
  if (kind === "transform") return JSON.stringify({ data: [] }, null, 2);

  const properties = inputSchema.properties;
  if (properties === null || typeof properties !== "object" || Array.isArray(properties)) {
    return "{}";
  }

  const blank: Record<string, unknown> = {};
  for (const [name, definition] of Object.entries(properties as Record<string, unknown>)) {
    const type =
      definition !== null && typeof definition === "object"
        ? (definition as { type?: unknown }).type
        : undefined;
    blank[name] = blankFor(type);
  }
  return JSON.stringify(blank, null, 2);
}

function blankFor(type: unknown): unknown {
  switch (type) {
    case "number":
    case "integer":
      return 0;
    case "boolean":
      return false;
    case "array":
      return [];
    case "object":
      return {};
    default:
      // Including an unknown type: `graph.tools._build_model` falls back to `str` for
      // anything it does not recognise, so a string is what the run would have expected.
      return "";
  }
}

/**
 * Where the agent form can start — or, as the other arm, why it cannot start at all.
 *
 * A union rather than a list with an `available` flag beside it, because the difference is
 * not a detail of the same screen: with no key anywhere, every field the form could render
 * would be collecting values for a request the API answers 422 to, and `usable: false` is
 * what stops a component reaching `provider` when there is no honest value for it. The
 * compiler enforces the branch that a boolean would only suggest.
 */
export type ProviderChoice =
  | {
      usable: true;
      /** Pickable: this deployment holds a key for each of these. */
      configured: Provider[];
      /** Supported, keyless, and shown anyway — see `unconfiguredLabel` for why. */
      unconfigured: Provider[];
      /** What the provider box starts on. */
      provider: string;
      /** What the model box starts on. */
      model: string;
    }
  | {
      usable: false;
      /** Every variable that would make the form usable, for whoever edits `.env`. */
      needs: string[];
    };

/**
 * The catalogue as the form has to read it.
 *
 * The order of `items` is the API's, which sorts them so a select box does not reorder
 * itself between releases; re-sorting here would be a second opinion about the same
 * question. `needs` is sorted, and separately, because it is read while editing a file
 * rather than while looking at this list.
 */
export function providerChoice(catalogue: ProviderCatalogue): ProviderChoice {
  const configured = catalogue.items.filter((provider) => provider.configured);
  if (configured.length === 0) {
    return { usable: false, needs: catalogue.items.map((entry) => entry.key_env_var).sort() };
  }

  // The deployment's stated default can itself be unconfigured — `DEFAULT_PROVIDER` and the
  // key variables are separate lines in `.env`, and nothing makes them agree — so it is
  // honoured only when it is available. Starting on it regardless would open the form on
  // the one choice guaranteed to be refused, which is the failure this whole route exists
  // to prevent; falling back to the first configured entry starts on one that works.
  const start = configured.find((entry) => entry.name === catalogue.default_provider) ?? configured[0];

  return {
    usable: true,
    configured,
    unconfigured: catalogue.items.filter((provider) => !provider.configured),
    provider: start.name,
    model: defaultModelFor(catalogue, start.name),
  };
}

/**
 * The model to offer for a provider.
 *
 * The deployment's `default_model` wins, but only for the provider it was set alongside:
 * `DEFAULT_MODEL` is that provider's model, and carrying it over to the other one hands
 * Anthropic a Gemini identifier — accepted at creation, since the API stores `model` as a
 * free string, and discovered as a failed run. For any other provider the registry's own
 * `default_model` is the only value known to belong to it.
 */
export function defaultModelFor(catalogue: ProviderCatalogue, provider: string): string {
  if (provider === catalogue.default_provider) return catalogue.default_model;
  // The `??` is for a name that is in no catalogue at all, which the select box cannot
  // produce; the deployment's default is a poor answer but a shorter path than propagating
  // an undefined into a form field.
  return (
    catalogue.items.find((entry) => entry.name === provider)?.default_model ??
    catalogue.default_model
  );
}

/** Every model a provider offers, or nothing at all for a name in no catalogue. */
export function modelsFor(catalogue: ProviderCatalogue, provider: string): string[] {
  return catalogue.items.find((entry) => entry.name === provider)?.models ?? [];
}

/**
 * What the model box should hold after the operator picks `provider`.
 *
 * One rule now that the box is a select: keep the current model if the new provider offers
 * it, otherwise take that provider's default. Every value in the box came from some
 * provider's catalogue, so "does this provider serve it" is the only question left.
 *
 * The rule this replaces was subtler and no longer has anything to decide. It tried to tell
 * a default the form had put there from a model the operator had typed, so that a
 * hand-typed identifier survived a provider switch — a distinction that mattered only while
 * the box was free text and the operator could type something no catalogue listed.
 */
export function modelForProvider(
  catalogue: ProviderCatalogue,
  provider: string,
  current: string,
): string {
  // Trimmed because the previous value may have come from the old free-text box, and
  // whitespace passes `required` while being no choice at all.
  if (modelsFor(catalogue, provider).includes(current.trim())) return current.trim();
  return defaultModelFor(catalogue, provider);
}

/**
 * How an unpickable provider reads in the list.
 *
 * Listed rather than filtered out, which is the API's decision as much as this one: it
 * returns the unconfigured entries instead of hiding them. A shorter select is a screen on
 * which "why can I not pick Anthropic?" has no answer anywhere in the product, and the
 * answer is one line in a file — so the option stays, disabled, carrying the variable.
 */
export function unconfiguredLabel(provider: Provider): string {
  return `${provider.name} — needs ${provider.key_env_var}`;
}

/**
 * A trigger registration as the form holds it: one shape covering three types of trigger.
 *
 * One draft rather than three because the form is one form — the operator picks a type and
 * the fields that do not apply are not rendered. What keeps that honest is
 * `triggerFromDraft` below, which drops the fields the chosen type has no use for instead of
 * sending them as empty strings.
 */
export type TriggerDraft = {
  name: string;
  type: TriggerType;
  agentId: string;
  inputTemplate: string;
  cronExpression: string;
  timezone: string;
  sourceAgentId: string;
  onStatus: string[];
  enabled: boolean;
};

/** The statuses a completion trigger may listen for, in the order the form offers them. */
export const CHAINABLE_STATUSES = ["succeeded", "failed", "exhausted", "cancelled"];

/**
 * The draft as a request body, or the first field that stopped it.
 *
 * Pure, like `toolFromDraft`, and for the same reason: the parsing happens before any
 * request exists, so "you left the expression empty" and "the server refused this" cannot
 * arrive through the same channel.
 *
 * The per-type rules are the API's own, restated here only so the answer arrives without a
 * round trip — the API and the database both enforce them, and this is the one of the three
 * that can point at the box.
 */
export function triggerFromDraft(draft: TriggerDraft): Parsed<TriggerCreate> {
  const name = draft.name.trim();
  if (name === "") {
    return { ok: false, failure: { source: "field", field: "name", problem: { reason: "required" } } };
  }
  const inputTemplate = draft.inputTemplate.trim();
  if (inputTemplate === "") {
    return {
      ok: false,
      failure: {
        source: "field",
        field: "input_template",
        problem: { reason: "requiredObjective" },
      },
    };
  }
  if (draft.agentId === "") {
    return { ok: false, failure: { source: "field", field: "agent", problem: { reason: "required" } } };
  }

  const body: TriggerCreate = {
    name,
    type: draft.type,
    agent_id: draft.agentId,
    input_template: inputTemplate,
    enabled: draft.enabled,
  };

  if (draft.type === "cron") {
    if (draft.cronExpression.trim() === "") {
      return {
        ok: false,
        failure: {
          source: "field",
          field: "cron_expression",
          problem: { reason: "requiredCron" },
        },
      };
    }
    if (draft.timezone.trim() === "") {
      return {
        ok: false,
        failure: {
          source: "field",
          field: "timezone",
          problem: { reason: "requiredTimezone" },
        },
      };
    }
    body.cron_expression = draft.cronExpression.trim();
    body.timezone = draft.timezone.trim();
  }

  if (draft.type === "agent_completion") {
    if (draft.sourceAgentId === "") {
      return {
        ok: false,
        failure: {
          source: "field",
          field: "source_agent_id",
          problem: { reason: "requiredSourceAgent" },
        },
      };
    }
    if (draft.onStatus.length === 0) {
      return {
        ok: false,
        failure: {
          source: "field",
          field: "on_status",
          problem: { reason: "requiredStatus" },
        },
      };
    }
    body.source_agent_id = draft.sourceAgentId;
    body.on_status = draft.onStatus;
  }

  return { ok: true, value: body };
}

/**
 * The URL a sender should be configured with, built once and never rebuilt.
 *
 * Composed in the browser from the page's own origin rather than returned by the API,
 * because the API does not know what hostname reached it — behind a reverse proxy the
 * request it sees and the URL an external system must call are different strings. What the
 * API supplies is the token; the origin is the one thing this side knows better.
 */
export function webhookUrl(origin: string, token: string): string {
  return `${origin.replace(/\/$/, "")}/hooks/${token}`;
}

/**
 * A trigger's next fire, as a sentence rather than a timestamp.
 *
 * Disabled beats scheduled: a disabled trigger keeps whatever `next_run_at` it had, and
 * showing that time is a promise the tick will not keep — it selects on `enabled`.
 */
export type NextRun =
  | { kind: "disabled" }
  | { kind: "onDelivery" }
  | { kind: "notScheduled" }
  | { kind: "at"; when: string };

export function nextRunLabel(trigger: Trigger): NextRun {
  if (!trigger.enabled) return { kind: "disabled" };
  if (trigger.type !== "cron") return { kind: "onDelivery" };
  if (trigger.next_run_at === null) return { kind: "notScheduled" };
  return { kind: "at", when: trigger.next_run_at };
}

/** The ceiling §7 fixes, repeated here so the form can stop before the API refuses. */
export const MAX_SUBAGENTS = 5;

/** One agent, reduced to what the delegation picker needs to decide about it. */
export type Delegatable = {
  id: string;
  name: string;
  status: string;
  subagents: { subagent_id: string }[];
};

/**
 * Which agents this one may be given as subagents, and why the others are out.
 *
 * The API refuses each of these by name, and this is the half that keeps an operator from
 * having to earn the refusal: a picker offering a choice that is always rejected is a picker
 * that teaches people to distrust it.
 *
 * Four exclusions, each mirroring a rule in `routes/agents._check_subagents`:
 *
 * - **itself**, which the database has a `CHECK` for;
 * - **anything not active**, because it refuses every run, so a coordinator holding one has a
 *   tool that always fails;
 * - **anything that already delegates**, which is the depth cap looking downwards;
 * - and **everything**, when this agent is already somebody's subagent — the same cap looking
 *   up. That one is not a filter on the list, it is the list being empty, and the form says so
 *   in words rather than showing an empty box.
 */
export function delegatableAgents(
  agents: Delegatable[],
  self: { id?: string; isSubagentOfSomebody: boolean },
): Delegatable[] {
  if (self.isSubagentOfSomebody) return [];
  return agents.filter(
    (agent) =>
      agent.id !== self.id && agent.status === "active" && agent.subagents.length === 0,
  );
}

/**
 * An alias suggested from an agent's name, so the common case needs no typing.
 *
 * The alias becomes a tool name — `delegate_to_<alias>` reaches a provider — so it is reduced
 * to what one may contain rather than to what reads nicely. A name that survives to nothing
 * answers the empty string, and the caller leaves the field for the operator: a generated
 * `agent_1` would be a name nobody chose appearing in a prompt nobody reads.
 */
export function aliasFromName(name: string): string {
  return name
    .normalize("NFD")
    // Combining marks, which is what `NFD` split the accents into: `pesquisa` from
    // `pesquisá`, rather than `pesquis`.
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 32);
}
