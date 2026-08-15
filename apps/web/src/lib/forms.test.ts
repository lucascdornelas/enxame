/**
 * The forms' behaviour, which is everything about them that is not markup: what a malformed
 * field says, how that differs from what a refusal says, and what a valid draft turns into.
 *
 * Assertions are on whole values rather than on fragments. `toThrow("...")` and `toContain`
 * match substrings, and every message here is a substring of a longer one that would be
 * wrong in a way such an assertion could not see — a failure reported against the wrong
 * field still contains the reason, and a raw API body still contains the detail.
 */

import { describe, expect, it, test } from "vitest";

import { ApiError, type Provider, type ProviderCatalogue, type Trigger } from "./api";
import {
  aliasFromName,
  blankInputFor,
  delegatableAgents,
  defaultModelFor,
  failureFrom,
  modelForProvider,
  modelsFor,
  parseJsonObject,
  nextRunLabel,
  providerChoice,
  toolFromDraft,
  triggerFromDraft,
  unconfiguredLabel,
  webhookUrl,
  type Failure,
  type Parsed,
  type ProviderChoice,
  type Delegatable,
  type ToolDraft,
  type TriggerDraft,
} from "./forms";

/** A draft that would be accepted, so each test can spoil exactly one thing about it. */
function draft(overrides: Partial<ToolDraft> = {}): ToolDraft {
  return {
    kind: "http",
    name: "weather",
    description: "Reads the current temperature for a city.",
    inputSchema: '{"type":"object","properties":{"city":{"type":"string"}}}',
    config: '{"method":"GET","url_template":"https://example.test/{city}"}',
    expression: "",
    enabled: true,
    ...overrides,
  };
}

/** The same, for the other kind: the two share a draft and share almost no fields. */
function transformDraft(overrides: Partial<ToolDraft> = {}): ToolDraft {
  return draft({
    kind: "transform",
    name: "summarise_orders",
    description: "Aggregates a list of orders. Use it after fetching them.",
    expression: "data[?status == 'late'] | length(@)",
    ...overrides,
  });
}

function accepted<T>(result: Parsed<T>): T {
  if (!result.ok) throw new Error(`expected acceptance, got ${JSON.stringify(result.failure)}`);
  return result.value;
}

function rejected<T>(result: Parsed<T>): Failure {
  if (result.ok) throw new Error(`expected a failure, got ${JSON.stringify(result.value)}`);
  return result.failure;
}

/** The failing field's name, and a check that the failure was blamed on a field at all. */
function blamedField(result: Parsed<unknown>): string {
  const failure = rejected(result);
  expect(failure.source).toBe("field");
  return failure.source === "field" ? failure.field : "";
}

describe("parsing a JSON field", () => {
  test("an object comes back as an object", () => {
    expect(parseJsonObject("config", '{"method":"GET"}')).toEqual({
      ok: true,
      value: { method: "GET" },
    });
  });

  test("a syntax error is reported against the field that holds it", () => {
    const failure = rejected(parseJsonObject("input_schema", '{"type":'));

    // The parser's wording is V8's; the field, the source and the category are ours, and a
    // regular expression pins the reason to a place rather than to a message.
    expect(failure).toMatchObject({ source: "field", field: "input_schema" });
    // The parser's own complaint is kept as data rather than as a sentence: it carries the
    // position, which is the only part of "this is not valid JSON" that helps in a
    // forty-line schema — and it is V8's wording, which no dictionary can translate.
    expect(failure.source === "field" && failure.problem.reason).toBe("invalidJson");
    expect(
      failure.source === "field" && failure.problem.reason === "invalidJson" && failure.problem.detail,
    ).toMatch(/\S/);
  });

  test("valid JSON that is not an object is still the field's problem", () => {
    // Each of these parses. Sending one earns a 422, which reads as the server refusing a
    // form the operator has no reason to think was wrong.
    // The found type travels as a token, not as the words "an array": the article is
    // Portuguese's problem as much as English's, and neither belongs in a pure parser.
    const notAnObject = (found: string) => ({
      ok: false,
      failure: { source: "field", field: "config", problem: { reason: "notAnObject", found } },
    });
    expect(parseJsonObject("config", "[1, 2]")).toEqual(notAnObject("array"));
    expect(parseJsonObject("config", "3")).toEqual(notAnObject("number"));
    expect(parseJsonObject("config", "null")).toEqual(notAnObject("null"));
    expect(parseJsonObject("config", '"{}"')).toEqual(notAnObject("string"));
  });
});

describe("building a tool from a draft", () => {
  test("a good draft becomes the body the API documents", () => {
    expect(accepted(toolFromDraft(draft()))).toEqual({
      kind: "http",
      name: "weather",
      description: "Reads the current temperature for a city.",
      input_schema: { type: "object", properties: { city: { type: "string" } } },
      config: { method: "GET", url_template: "https://example.test/{city}" },
      enabled: true,
    });
  });

  test("the name is trimmed, because the API's pattern has no room for a space", () => {
    const tool = accepted(toolFromDraft(draft({ name: "  weather \n", description: " reads it " })));

    expect(tool.name).toBe("weather");
    expect(tool.description).toBe("reads it");
  });

  test("a malformed schema is a field failure, and no body is produced", () => {
    expect(blamedField(toolFromDraft(draft({ inputSchema: "{" })))).toBe("input_schema");
  });

  test("a malformed config is named as config, not as the schema", () => {
    expect(blamedField(toolFromDraft(draft({ config: "{oops}" })))).toBe("config");
  });

  test("when both fields are malformed the first box on the screen is the one reported", () => {
    expect(blamedField(toolFromDraft(draft({ inputSchema: "{", config: "{" })))).toBe("input_schema");
  });

  test("a disabled tool stays disabled in the body", () => {
    expect(accepted(toolFromDraft(draft({ enabled: false }))).enabled).toBe(false);
  });
});

describe("building a transform tool from a draft", () => {
  test("the body carries the expression and no input schema at all", () => {
    expect(accepted(toolFromDraft(transformDraft()))).toEqual({
      kind: "transform",
      name: "summarise_orders",
      description: "Aggregates a list of orders. Use it after fetching them.",
      config: { expression: "data[?status == 'late'] | length(@)" },
      enabled: true,
    });
  });

  test("input_schema is absent rather than empty", () => {
    // The platform generates it (§4.2.3), and the two arguments *are* the calling
    // convention. Sending `{}` would be this form having an opinion about a contract it
    // does not own — and `validate_input_schema` would refuse it, which reads to the
    // operator as their registration being wrong.
    expect("input_schema" in accepted(toolFromDraft(transformDraft()))).toBe(false);
  });

  test("the JSON boxes of the other kind are not read, however broken they are", () => {
    // The two kinds share one draft because they share one form, and the boxes the chosen
    // kind does not render keep whatever they last held. Parsing them anyway would refuse a
    // transform for a malformed HTTP config the operator cannot even see.
    const built = toolFromDraft(transformDraft({ inputSchema: "{", config: "{oops}" }));

    expect(accepted(built).config).toEqual({ expression: "data[?status == 'late'] | length(@)" });
  });

  test("an empty expression is a field failure, named for the box on the screen", () => {
    expect(blamedField(toolFromDraft(transformDraft({ expression: "   " })))).toBe("expression");
  });

  test("an invalid expression is left to the API, which is the only one that compiles it", () => {
    // Deliberately accepted here. Restating JMESPath's grammar in the browser would be a
    // second grammar to keep in step with the real one, and the two would disagree exactly
    // where it matters — on the expressions near the edge of what the parser accepts.
    expect(accepted(toolFromDraft(transformDraft({ expression: "data[?" }))).config).toEqual({
      expression: "data[?",
    });
  });
});

describe("sorting a thrown value", () => {
  test("an ApiError is the server refusing, with its status kept", () => {
    expect(failureFrom(new ApiError(409, "a tool with that name already exists"))).toEqual({
      source: "server",
      status: 409,
      detail: "a tool with that name already exists",
      code: undefined,
    });
  });

  test("the refusal carries the code the interface translates", () => {
    expect(
      failureFrom(new ApiError(409, "a tool with that name already exists", "tool_name_taken")),
    ).toEqual({
      source: "server",
      status: 409,
      detail: "a tool with that name already exists",
      code: "tool_name_taken",
    });
  });

  test("anything else is the request not arriving", () => {
    expect(failureFrom(new TypeError("fetch failed"))).toEqual({
      source: "transport",
      detail: "fetch failed",
    });
  });

  test("a thrown non-error still reads as something", () => {
    expect(failureFrom("boom")).toEqual({ source: "transport", detail: "boom" });
  });
});

describe("the test box's starting value", () => {
  test("every property is offered, typed the way the schema declares it", () => {
    const blank = blankInputFor({
      type: "object",
      properties: {
        city: { type: "string" },
        days: { type: "integer" },
        metric: { type: "boolean" },
        tags: { type: "array" },
        extra: { type: "object" },
        guess: {},
      },
    });

    expect(JSON.parse(blank)).toEqual({
      city: "",
      days: 0,
      metric: false,
      tags: [],
      extra: {},
      guess: "",
    });
  });

  test("a schema with no usable properties still gives a valid starting point", () => {
    // Refused at registration, but reachable by whoever writes to the database by hand —
    // and a crash here would take out the whole list, not just one box.
    expect(blankInputFor({ type: "object" })).toBe("{}");
    expect(blankInputFor({ properties: [] })).toBe("{}");
    expect(blankInputFor({ properties: null })).toBe("{}");
  });

  test("a transform starts on inline data, never on a source_step", () => {
    // Offering both is offering the one combination the executor always refuses: they are
    // mutually exclusive. And `source_step` can never work from this page — the test route
    // runs the tool with no run around it, so there is no history to point into. Starting
    // on an array because that is the shape most expressions are written against, and an
    // empty one still proves the expression parses.
    const blank = JSON.parse(
      blankInputFor(
        {
          type: "object",
          properties: { source_step: { type: "integer" }, data: {} },
        },
        "transform",
      ),
    );

    expect(blank).toEqual({ data: [] });
  });
});

/** One entry of the catalogue, defaulted to the shape `GET /providers` actually returns. */
function anthropic(configured: boolean): Provider {
  return {
    name: "anthropic",
    configured,
    key_env_var: "ANTHROPIC_API_KEY",
    default_model: "claude-opus-5",
    models: ["claude-haiku-4-5", "claude-opus-5", "claude-sonnet-5"],
  };
}

function google(configured: boolean): Provider {
  return {
    name: "google",
    configured,
    key_env_var: "GOOGLE_API_KEY",
    default_model: "gemini-3.5-flash",
    models: ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite"],
  };
}

/**
 * A catalogue in the API's own order (`sorted(PROVIDERS)`), with both keys present.
 *
 * Overrides rather than arguments, so each test spoils exactly one thing — the same shape
 * the tool draft above uses.
 */
function catalogue(overrides: Partial<ProviderCatalogue> = {}): ProviderCatalogue {
  return {
    default_provider: "google",
    default_model: "gemini-3.5-flash",
    items: [anthropic(true), google(true)],
    ...overrides,
  };
}

/** The usable arm, and a check that the choice was usable at all. */
function usable(choice: ProviderChoice): Extract<ProviderChoice, { usable: true }> {
  if (!choice.usable) throw new Error(`expected a usable choice, needs ${choice.needs.join(", ")}`);
  return choice;
}

function names(providers: Provider[]): string[] {
  return providers.map((provider) => provider.name);
}

describe("where the agent form starts", () => {
  test("it opens on the provider and model this deployment says it defaults to", () => {
    const choice = usable(providerChoice(catalogue()));

    expect(choice.provider).toBe("google");
    expect(choice.model).toBe("gemini-3.5-flash");
  });

  test("only a provider with a key is offered, and the other one is still listed", () => {
    const choice = usable(providerChoice(catalogue({ items: [anthropic(false), google(true)] })));

    // Whole lists, not `toContain`: an implementation that offered both would satisfy a
    // containment check on the configured one, and offering a keyless provider is the one
    // mistake this function exists to prevent.
    expect(names(choice.configured)).toEqual(["google"]);
    expect(names(choice.unconfigured)).toEqual(["anthropic"]);
  });

  test("the API's order is kept, so the select box does not reorder itself", () => {
    const choice = usable(providerChoice(catalogue({ items: [google(true), anthropic(true)] })));

    expect(names(choice.configured)).toEqual(["google", "anthropic"]);
  });

  test("a default provider with no key is not what the form opens on", () => {
    // `DEFAULT_PROVIDER=anthropic` with only `GOOGLE_API_KEY` set: honouring it would open
    // the form on the one choice `AgentCreate` is guaranteed to answer 422 for.
    const choice = usable(
      providerChoice(
        catalogue({
          default_provider: "anthropic",
          default_model: "claude-opus-5",
          items: [anthropic(false), google(true)],
        }),
      ),
    );

    expect(choice.provider).toBe("google");
    // And the model follows the provider it landed on, rather than staying on the default
    // model of the provider it refused to start with.
    expect(choice.model).toBe("gemini-3.5-flash");
  });

  test("with no key anywhere there is no form, and every variable is named", () => {
    // Deliberately not in the API's order: this list is read while editing `.env`, so it is
    // sorted on its own terms rather than left in whatever order the catalogue arrived in.
    const choice = providerChoice(catalogue({ items: [google(false), anthropic(false)] }));

    expect(choice).toEqual({
      usable: false,
      needs: ["ANTHROPIC_API_KEY", "GOOGLE_API_KEY"],
    });
  });

  test("a catalogue with no providers at all is unusable rather than an exception", () => {
    expect(providerChoice(catalogue({ items: [] }))).toEqual({ usable: false, needs: [] });
  });
});

describe("the model a provider defaults to", () => {
  test("the deployment's own default wins for the provider it was set with", () => {
    // `DEFAULT_MODEL` naming something other than the registry's default for that provider
    // is the whole reason the envelope carries it.
    const deployment = catalogue({ default_model: "gemini-2.5-flash" });

    expect(defaultModelFor(deployment, "google")).toBe("gemini-2.5-flash");
  });

  test("the deployment's default is never carried to the other provider", () => {
    const deployment = catalogue({ default_model: "gemini-2.5-flash" });

    // `gemini-2.5-flash` would be stored without complaint — `model` is a free string on
    // the API's side — and discovered as a failed run.
    expect(defaultModelFor(deployment, "anthropic")).toBe("claude-opus-5");
  });

  test("a name in no catalogue falls back rather than producing undefined", () => {
    expect(defaultModelFor(catalogue(), "openai")).toBe("gemini-3.5-flash");
  });
});

describe("the model box following the provider", () => {
  test("a model the new provider does not offer is replaced by its default", () => {
    expect(modelForProvider(catalogue(), "anthropic", "gemini-3.5-flash")).toBe("claude-opus-5");
  });

  test("a model the new provider does offer is kept", () => {
    // Re-picking the same provider, or any switch where both catalogues happen to contain
    // the value, must not move a deliberate choice.
    expect(modelForProvider(catalogue(), "anthropic", "claude-haiku-4-5")).toBe("claude-haiku-4-5");
    expect(modelForProvider(catalogue(), "google", "gemini-2.5-flash")).toBe("gemini-2.5-flash");
  });

  test("an empty box takes the default rather than staying empty", () => {
    expect(modelForProvider(catalogue(), "anthropic", "")).toBe("claude-opus-5");
  });

  test("the deployment's default is kept only where the provider actually offers it", () => {
    // `DEFAULT_MODEL` and the key variables are separate lines in `.env` and nothing makes
    // them agree, so the deployment's default may belong to neither catalogue.
    const deployment = catalogue({ default_model: "gemini-2.5-flash" });

    expect(modelForProvider(deployment, "anthropic", "gemini-2.5-flash")).toBe("claude-opus-5");
    expect(modelForProvider(deployment, "google", "gemini-2.5-flash")).toBe("gemini-2.5-flash");
  });

  test("a provider in no catalogue falls back rather than producing undefined", () => {
    // Unreachable from a select, and a crash here would take out the whole form.
    expect(modelForProvider(catalogue(), "openai", "claude-opus-5")).toBe("gemini-3.5-flash");
  });
});

describe("the models a provider offers", () => {
  test("the list is the catalogue's, so the select cannot offer a refused model", () => {
    expect(modelsFor(catalogue(), "anthropic")).toEqual([
      "claude-haiku-4-5",
      "claude-opus-5",
      "claude-sonnet-5",
    ]);
  });

  test("a provider in no catalogue offers nothing rather than throwing", () => {
    expect(modelsFor(catalogue(), "openai")).toEqual([]);
  });
});

describe("naming a provider that cannot be picked", () => {
  test("the label carries the variable that would enable it", () => {
    // The whole string: "anthropic" alone is a substring of every wording this could take,
    // including one that dropped the variable and left the operator nowhere to go.
    expect(unconfiguredLabel(anthropic(false))).toBe("anthropic — needs ANTHROPIC_API_KEY");
  });
});

describe("triggerFromDraft", () => {
  const base: TriggerDraft = {
    name: "daily report",
    type: "cron",
    agentId: "a1",
    inputTemplate: "Summarise yesterday.",
    cronExpression: "0 8 * * *",
    timezone: "America/Sao_Paulo",
    sourceAgentId: "",
    onStatus: ["succeeded"],
    enabled: true,
  };

  it("builds a schedule with its expression and zone", () => {
    const built = triggerFromDraft(base);

    expect(built.ok).toBe(true);
    if (!built.ok) return;
    expect(built.value.cron_expression).toBe("0 8 * * *");
    expect(built.value.timezone).toBe("America/Sao_Paulo");
  });

  it("refuses a schedule with no expression, naming the field", () => {
    const built = triggerFromDraft({ ...base, cronExpression: "  " });

    expect(built.ok).toBe(false);
    if (built.ok) return;
    expect(built.failure).toEqual({
      source: "field",
      field: "cron_expression",
      problem: { reason: "requiredCron" },
    });
  });

  it("refuses a schedule with no zone", () => {
    // "08:00" is not a time until somebody says where. Left blank, the run would happen at
    // 08:00 UTC and the operator would find out in the run list.
    const built = triggerFromDraft({ ...base, timezone: "" });

    expect(built.ok).toBe(false);
    if (built.ok) return;
    expect(built.failure).toMatchObject({ field: "timezone" });
  });

  it("leaves the schedule fields off a webhook", () => {
    // The form keeps its cron boxes populated when the type changes, so sending them would
    // store a schedule on a trigger that has none — and the database's CHECK would take it.
    const built = triggerFromDraft({ ...base, type: "webhook" });

    expect(built.ok).toBe(true);
    if (!built.ok) return;
    expect(built.value.cron_expression).toBeUndefined();
    expect(built.value.timezone).toBeUndefined();
  });

  it("requires an agent to follow for a chained trigger", () => {
    const built = triggerFromDraft({ ...base, type: "agent_completion" });

    expect(built.ok).toBe(false);
    if (built.ok) return;
    expect(built.failure).toMatchObject({ field: "source_agent_id" });
  });

  it("refuses a chained trigger that listens for nothing", () => {
    // A trigger that can never fire is almost always a mistake, and it is far cheaper to
    // refuse it here than to investigate later why a pipeline stops at its second link.
    const built = triggerFromDraft({
      ...base,
      type: "agent_completion",
      sourceAgentId: "a2",
      onStatus: [],
    });

    expect(built.ok).toBe(false);
    if (built.ok) return;
    expect(built.failure).toMatchObject({ field: "on_status" });
  });

  it("carries the statuses a chained trigger listens for", () => {
    const built = triggerFromDraft({
      ...base,
      type: "agent_completion",
      sourceAgentId: "a2",
      onStatus: ["failed", "exhausted"],
    });

    expect(built.ok).toBe(true);
    if (!built.ok) return;
    expect(built.value.on_status).toEqual(["failed", "exhausted"]);
  });

  it("refuses an empty input template", () => {
    const built = triggerFromDraft({ ...base, inputTemplate: "   " });

    expect(built.ok).toBe(false);
    if (built.ok) return;
    expect(built.failure).toMatchObject({ field: "input_template" });
  });

  it("trims what it sends", () => {
    const built = triggerFromDraft({ ...base, name: "  daily report  " });

    expect(built.ok).toBe(true);
    if (!built.ok) return;
    expect(built.value.name).toBe("daily report");
  });
});

describe("webhookUrl", () => {
  it("builds the URL a sender is configured with", () => {
    expect(webhookUrl("https://enxame.example", "abc")).toBe("https://enxame.example/hooks/abc");
  });

  it("does not double the slash when the origin carries one", () => {
    expect(webhookUrl("https://enxame.example/", "abc")).toBe("https://enxame.example/hooks/abc");
  });
});

describe("nextRunLabel", () => {
  const trigger: Trigger = {
    id: "t1",
    name: "daily",
    type: "cron",
    agent_id: "a1",
    input_template: "x",
    cron_expression: "0 8 * * *",
    timezone: "UTC",
    source_agent_id: null,
    on_status: null,
    enabled: true,
    has_webhook_token: false,
    next_run_at: "2026-08-14T11:00:00Z",
    last_run_at: null,
    created_at: "2026-08-13T00:00:00Z",
  };

  it("shows when a schedule is next due", () => {
    // The instant travels as itself. It is the one case with something to show rather than
    // something to say, so it is the one case the interface does not have to word.
    expect(nextRunLabel(trigger)).toEqual({ kind: "at", when: "2026-08-14T11:00:00Z" });
  });

  it("says disabled rather than showing a time that will not happen", () => {
    // A disabled trigger keeps whatever `next_run_at` it had, and the tick selects on
    // `enabled` — so showing the time would be a promise nothing intends to keep.
    expect(nextRunLabel({ ...trigger, enabled: false })).toEqual({ kind: "disabled" });
  });

  it("says what a webhook waits for instead of a time", () => {
    expect(nextRunLabel({ ...trigger, type: "webhook" })).toEqual({ kind: "onDelivery" });
  });
});

describe("delegatableAgents", () => {
  const agent = (id: string, overrides: Partial<Delegatable> = {}): Delegatable => ({
    id,
    name: id,
    status: "active",
    subagents: [],
    ...overrides,
  });

  test("an ordinary active agent is offered", () => {
    expect(
      delegatableAgents([agent("a")], { id: "coord", isSubagentOfSomebody: false }),
    ).toHaveLength(1);
  });

  test("an agent cannot be offered itself", () => {
    expect(delegatableAgents([agent("coord")], { id: "coord", isSubagentOfSomebody: false })).toEqual(
      [],
    );
  });

  test("an agent that is not active is left out", () => {
    // It refuses every run, so a coordinator holding one has a tool that always fails.
    const agents = [agent("paused", { status: "paused" }), agent("archived", { status: "archived" })];

    expect(delegatableAgents(agents, { id: "coord", isSubagentOfSomebody: false })).toEqual([]);
  });

  test("an agent that already delegates is left out", () => {
    const agents = [agent("middle", { subagents: [{ subagent_id: "leaf" }] })];

    expect(delegatableAgents(agents, { id: "coord", isSubagentOfSomebody: false })).toEqual([]);
  });

  test("an agent that is already somebody's subagent may pick nobody at all", () => {
    // The depth cap looking up rather than down. Not a filter — the whole list is empty, and
    // the form says why instead of showing a box with nothing in it.
    expect(
      delegatableAgents([agent("a"), agent("b")], { id: "leaf", isSubagentOfSomebody: true }),
    ).toEqual([]);
  });

  test("a registration has no id yet and excludes nothing on that account", () => {
    expect(delegatableAgents([agent("a")], { isSubagentOfSomebody: false })).toHaveLength(1);
  });
});

describe("aliasFromName", () => {
  test("a plain name becomes a tool name", () => {
    expect(aliasFromName("pesquisa")).toBe("pesquisa");
  });

  test("spaces and punctuation become underscores", () => {
    expect(aliasFromName("Analista de Clima")).toBe("analista_de_clima");
    expect(aliasFromName("weather — briefing")).toBe("weather_briefing");
  });

  test("accents are folded rather than dropped", () => {
    // `NFD` splits the accent off and the mark is removed, so `pesquisá` keeps its last
    // letter. Stripping the whole character would answer `pesquis`.
    expect(aliasFromName("pesquisá")).toBe("pesquisa");
    expect(aliasFromName("Ação")).toBe("acao");
  });

  test("it is trimmed to what a tool name may be", () => {
    expect(aliasFromName("x".repeat(40))).toHaveLength(32);
    expect(aliasFromName("__leading and trailing__")).toBe("leading_and_trailing");
  });

  test("a name with nothing usable in it answers empty, and the caller asks", () => {
    // A generated `agent_1` would be a name nobody chose, appearing in a prompt nobody reads.
    expect(aliasFromName("!!!")).toBe("");
  });
});
