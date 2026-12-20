/**
 * The client is the one piece of this app with behaviour rather than markup, and all of it
 * is here: which base a call goes to, how a path is built, what a 204 means, and what an
 * operator is shown when the API refuses. The pages are left to the browser.
 */

import { afterEach, describe, expect, test, vi } from "vitest";

import { ApiError, api, apiBase, isRunFinished, serverApiBase } from "./api";

const API_URL = process.env.API_URL;

afterEach(() => {
  // `window` is stubbed to stand in for the browser; `API_URL` is restored rather than
  // deleted because the suite may itself be run with one set.
  vi.unstubAllGlobals();
  if (API_URL === undefined) delete process.env.API_URL;
  else process.env.API_URL = API_URL;
});

/** Answer the next `fetch` with this response, and hand back the spy that recorded it. */
function respondWith(response: Response) {
  // Typed by signature rather than inferred from the implementation: an implementation that
  // ignores its arguments infers an empty tuple, and every assertion about the recorded call
  // then fails to compile rather than failing to hold.
  const spy = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => response);
  vi.stubGlobal("fetch", spy);
  return spy;
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

/** Stand in for a browser: the client only asks whether `window` exists. */
function inBrowser() {
  vi.stubGlobal("window", {});
}

/**
 * The `ApiError` a call rejected with, for assertions on the whole message.
 *
 * `rejects.toThrow("...")` matches a substring, which every one of these messages is of the
 * JSON body it was extracted from — so a client that had stopped extracting anything and
 * handed over the raw body would still pass. What is being tested is what an operator reads,
 * and that is the message entire.
 */
async function refusal(call: Promise<unknown>): Promise<ApiError> {
  const reason = await call.then(
    () => null,
    (thrown) => thrown,
  );
  expect(reason).toBeInstanceOf(ApiError);
  return reason as ApiError;
}

describe("base selection", () => {
  test("a server call is absolute, from API_URL", () => {
    process.env.API_URL = "http://api:8000";
    expect(apiBase()).toBe("http://api:8000/api/v1");
  });

  test("a server call falls back to localhost when API_URL is unset", () => {
    delete process.env.API_URL;
    expect(apiBase()).toBe("http://localhost:8000/api/v1");
  });

  test("a browser call is relative, to the same-origin proxy", () => {
    process.env.API_URL = "http://api:8000";
    inBrowser();
    expect(apiBase()).toBe("/api");
  });

  test("serverApiBase refuses to answer in the browser", () => {
    process.env.API_URL = "http://api:8000";
    inBrowser();
    expect(() => serverApiBase()).toThrow(/server-only/);
  });

  test("a request from the server goes to the API host", async () => {
    process.env.API_URL = "http://api:8000";
    const spy = respondWith(json({ items: [] }));

    await api.listTools();

    expect(spy.mock.calls[0][0]).toBe("http://api:8000/api/v1/tools");
  });

  test("a request from the browser goes to the proxy, never to API_URL", async () => {
    process.env.API_URL = "http://api:8000";
    inBrowser();
    const spy = respondWith(json({ items: [] }));

    await api.listTools();

    expect(spy.mock.calls[0][0]).toBe("/api/tools");
  });
});

describe("requests", () => {
  test("a body is sent as JSON with the content type the API requires", async () => {
    const spy = respondWith(json({ id: "1" }, 201));

    await api.createAgent({ name: "a", objective: "o" });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/agents");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBe(JSON.stringify({ name: "a", objective: "o" }));
    expect(init?.headers).toMatchObject({ "content-type": "application/json" });
    expect(init?.cache).toBe("no-store");
  });

  test("the run list is unfiltered by default", async () => {
    const spy = respondWith(json({ items: [] }));

    await api.listRuns();

    expect(spy.mock.calls[0][0]).toBe("http://localhost:8000/api/v1/runs");
  });

  test("the run list filters by agent, with the id escaped", async () => {
    const spy = respondWith(json({ items: [] }));

    await api.listRuns({ agentId: "a b&c" });

    expect(spy.mock.calls[0][0]).toBe("http://localhost:8000/api/v1/runs?agent_id=a+b%26c");
  });

  test("a cursor travels untouched but escaped", async () => {
    // Base64url can contain `-` and `_`, which are safe, but the value is opaque and this
    // side must not assume that: it is built by the API and passed back verbatim.
    const spy = respondWith(json({ items: [], next_cursor: null }));

    await api.listRuns({ cursor: "abc-_123=" });

    expect(spy.mock.calls[0][0]).toBe("http://localhost:8000/api/v1/runs?cursor=abc-_123%3D");
  });

  test("the run page keeps its envelope, cursor and all", async () => {
    // Not unwrapped to `.items`, unlike every other list here: without `next_cursor` a
    // caller cannot tell a complete history from a truncated one, which was the defect.
    respondWith(json({ items: [{ id: "r1" }], next_cursor: "abc" }));

    await expect(api.listRuns()).resolves.toEqual({ items: [{ id: "r1" }], next_cursor: "abc" });
  });

  test("a list response is unwrapped to its items", async () => {
    respondWith(json({ items: [{ id: "t1" }] }));

    await expect(api.listTools()).resolves.toEqual([{ id: "t1" }]);
  });

  test("the provider catalogue is kept whole, envelope and all", async () => {
    // Not `.items`, unlike every other list. `default_provider` is how the form learns which
    // provider this deployment actually starts on, and a client that unwrapped the envelope
    // would leave the form to hard-code the API's source-level literal instead.
    const catalogue = {
      default_provider: "google",
      default_model: "gemini-2.5-pro",
      items: [
        {
          name: "anthropic",
          configured: false,
          key_env_var: "ANTHROPIC_API_KEY",
          default_model: "claude-opus-5",
        },
        {
          name: "google",
          configured: true,
          key_env_var: "GOOGLE_API_KEY",
          default_model: "gemini-2.5-pro",
        },
      ],
    };
    const spy = respondWith(json(catalogue));

    await expect(api.listProviders()).resolves.toEqual(catalogue);

    expect(spy.mock.calls[0][0]).toBe("http://localhost:8000/api/v1/providers");
  });

  test("the provider catalogue is a plain GET, with no key asked for anywhere", async () => {
    const spy = respondWith(json({ default_provider: "google", default_model: "m", items: [] }));

    await api.listProviders();

    const [url, init] = spy.mock.calls[0];
    // The whole point of the route is that a key is never in flight: no query string can ask
    // for one, and no body can carry one back.
    expect(url).toBe("http://localhost:8000/api/v1/providers");
    expect(init?.method).toBeUndefined();
    expect(init?.body).toBeUndefined();
  });

  test("an agent is created with the provider and model the form chose", async () => {
    const spy = respondWith(json({ id: "1" }, 201));

    await api.createAgent({
      name: "a",
      objective: "o",
      provider: "anthropic",
      model: "claude-opus-5",
    });

    expect(spy.mock.calls[0][1]?.body).toBe(
      JSON.stringify({
        name: "a",
        objective: "o",
        provider: "anthropic",
        model: "claude-opus-5",
      }),
    );
  });

  test("a 204 resolves without trying to parse an empty body", async () => {
    respondWith(new Response(null, { status: 204 }));

    await expect(api.deleteTool("t1")).resolves.toBeUndefined();
  });

  test("an upload sends the form data with no content type of its own", async () => {
    // The one call that must *not* carry `content-type: application/json`. A multipart body
    // needs a boundary, and only whoever serialises the body can name it — the browser sets
    // the header when it is left unset, and overrides nothing when it is not. Set here, the
    // API receives a multipart body announced as JSON and finds no parts in it.
    const spy = respondWith(json({ id: "d1", status: "pending" }, 202));
    const file = new File(["# Runbook"], "runbook.md", { type: "text/markdown" });

    await api.uploadDocument("kb-1", file);

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/knowledge-bases/kb-1/documents");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBeInstanceOf(FormData);
    expect((init?.body as FormData).get("file")).toBe(file);
    expect(new Headers(init?.headers).get("content-type")).toBeNull();
  });

  test("a search sends its query escaped", async () => {
    const spy = respondWith(json({ query: "a&b", hits: [] }));

    await api.searchKnowledgeBase("kb-1", "a&b");

    expect(spy.mock.calls[0][0]).toBe(
      "http://localhost:8000/api/v1/knowledge-bases/kb-1/search?query=a%26b",
    );
  });

  test("the search keeps its envelope, query and all", async () => {
    // The query comes back because the answer is about *that* question: a screen that showed
    // hits beside a box the operator had since edited would be reporting the wrong pairing.
    respondWith(json({ query: "restart", hits: [{ document: "r.md", score: 0.8, excerpt: "x" }] }));

    await expect(api.searchKnowledgeBase("kb-1", "restart")).resolves.toEqual({
      query: "restart",
      hits: [{ document: "r.md", score: 0.8, excerpt: "x" }],
    });
  });

  test("getRunFeedback queries the run feedback endpoint", async () => {
    const feedback = {
      id: "fb-1",
      workspace_id: "ws-1",
      run_id: "run-1",
      rating: "positive",
      corrected_output: "Good output",
      operator_notes: "Checked",
      created_at: "2026-09-13T12:00:00Z",
      updated_at: "2026-09-13T12:00:00Z",
    };
    const spy = respondWith(json(feedback));

    const res = await api.getRunFeedback("run-1");
    expect(res).toEqual(feedback);
    expect(spy.mock.calls[0][0]).toBe("http://localhost:8000/api/v1/runs/run-1/feedback");
  });

  test("submitRunFeedback posts the feedback body", async () => {
    const feedback = {
      id: "fb-1",
      workspace_id: "ws-1",
      run_id: "run-1",
      rating: "positive",
      corrected_output: "Ideal response",
      operator_notes: "Notes",
      created_at: "2026-09-13T12:00:00Z",
      updated_at: "2026-09-13T12:00:00Z",
    };
    const spy = respondWith(json(feedback));

    const res = await api.submitRunFeedback("run-1", {
      rating: "positive",
      corrected_output: "Ideal response",
      operator_notes: "Notes",
    });

    expect(res).toEqual(feedback);
    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/runs/run-1/feedback");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      rating: "positive",
      corrected_output: "Ideal response",
      operator_notes: "Notes",
    });
  });

  test("promoteRunToKnowledge posts payload to promote endpoint", async () => {
    const doc = {
      id: "doc-1",
      filename: "Case 123.md",
      content_type: "text/markdown",
      size_bytes: 150,
      status: "pending",
      error: null,
      chunk_count: 0,
      source_run_id: "run-1",
      created_at: "2026-09-14T12:00:00Z",
    };
    const spy = respondWith(json(doc, 202));

    const res = await api.promoteRunToKnowledge("run-1", {
      knowledge_base_id: "kb-1",
      title: "Case 123",
      content: "# Question\nHelp\n# Answer\nFixed",
    });

    expect(res).toEqual(doc);
    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/runs/run-1/promote-to-knowledge");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      knowledge_base_id: "kb-1",
      title: "Case 123",
      content: "# Question\nHelp\n# Answer\nFixed",
    });
  });
});

describe("failures", () => {
  test("the API's detail is what the operator is shown, without the JSON around it", async () => {
    respondWith(json({ detail: "a tool with that name already exists" }, 409));

    const error = await refusal(api.createTool({} as never));

    expect(error.message).toBe("a tool with that name already exists");
  });

  test("the status survives on the error, so a 409 is not a 500", async () => {
    respondWith(json({ detail: "the tool is in use by an agent" }, 409));

    const error = await refusal(api.deleteTool("t1"));

    expect(error.status).toBe(409);
  });

  test("a 422 names each field that was rejected", async () => {
    respondWith(
      json(
        {
          detail: [
            { loc: ["body", "config", "url_template"], msg: "url must be absolute" },
            { loc: ["body", "name"], msg: "string does not match pattern" },
          ],
        },
        422,
      ),
    );

    const error = await refusal(api.createTool({} as never));

    expect(error.message).toBe(
      "config.url_template: url must be absolute; name: string does not match pattern",
    );
  });

  test("a body that is not JSON is reported as it arrived", async () => {
    respondWith(new Response("<html>502 Bad Gateway</html>", { status: 502 }));

    const error = await refusal(api.listTools());

    expect(error.message).toBe("<html>502 Bad Gateway</html>");
    expect(error.status).toBe(502);
  });

  test("an empty body still reads as something", async () => {
    respondWith(new Response(null, { status: 500 }));

    const error = await refusal(api.listTools());

    expect(error.message).toBe("HTTP 500");
  });

  test("the API's code survives on the error, which is what gets translated", async () => {
    respondWith(json({ detail: "the tool is in use by an agent", code: "tool_in_use" }, 409));

    const error = await refusal(api.deleteTool("t1"));

    expect(error.code).toBe("tool_in_use");
  });

  test("a refusal with no code leaves it undefined rather than inventing one", async () => {
    // FastAPI's own refusals — an unknown path, a method that is not allowed — carry no
    // code, and neither does a proxy's HTML error page. `undefined` is what makes the
    // translation table fall back to the sentence instead of matching some catch-all entry.
    respondWith(json({ detail: "Not Found" }, 404));

    const error = await refusal(api.listTools());

    expect(error.code).toBeUndefined();
  });

  test("a code of the wrong type is treated as absent", async () => {
    // Nothing upstream should send one, and that is the point: a number here would reach a
    // dictionary lookup as `dict[3]` and read as a missing translation rather than as a
    // malformed response.
    respondWith(json({ detail: "odd", code: 3 }, 500));

    const error = await refusal(api.listTools());

    expect(error.code).toBeUndefined();
  });
});

describe("contact memories", () => {
  test("listContactMemories sends contact id and query params", async () => {
    const spy = respondWith(json({ items: [] }));
    await api.listContactMemories("user/123", "preference");

    expect(spy.mock.calls[0][0]).toBe(
      "http://localhost:8000/api/v1/contacts/user%2F123/memories?category=preference",
    );
  });

  test("createContactMemory posts body to contact memories", async () => {
    const spy = respondWith(json({ id: "mem-1" }, 201));
    await api.createContactMemory("user-1", {
      fact: "Prefers morning calls",
      category: "preference",
    });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/contacts/user-1/memories");
    expect(init?.method).toBe("POST");
    expect(init?.body).toBe(
      JSON.stringify({ fact: "Prefers morning calls", category: "preference" }),
    );
  });

  test("updateContactMemory patches body", async () => {
    const spy = respondWith(json({ id: "mem-1" }));
    await api.updateContactMemory("user-1", "mem-1", {
      fact: "Prefers evening calls",
    });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/contacts/user-1/memories/mem-1");
    expect(init?.method).toBe("PATCH");
    expect(init?.body).toBe(JSON.stringify({ fact: "Prefers evening calls" }));
  });

  test("deleteContactMemory sends DELETE", async () => {
    const spy = respondWith(new Response(null, { status: 204 }));
    await api.deleteContactMemory("user-1", "mem-1");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/contacts/user-1/memories/mem-1");
    expect(init?.method).toBe("DELETE");
  });

  test("purgeContactMemories sends DELETE and returns purged count", async () => {
    const spy = respondWith(json({ purged_count: 5, external_contact_id: "user-1" }));
    const result = await api.purgeContactMemories("user-1");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/contacts/user-1/memories");
    expect(init?.method).toBe("DELETE");
    expect(result).toEqual({ purged_count: 5, external_contact_id: "user-1" });
  });

  test("exportBlueprint fetches yaml and parses filename from content-disposition", async () => {
    const spy = respondWith(
      new Response("version: '3.0'", {
        status: 200,
        headers: {
          "content-type": "application/x-yaml",
          "content-disposition": 'attachment; filename="blueprint-prod.yaml"',
        },
      }),
    );

    const result = await api.exportBlueprint();

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/workspaces/export-blueprint");
    expect(init?.headers).toEqual({ Accept: "application/x-yaml, text/yaml" });
    expect(result.yaml).toBe("version: '3.0'");
    expect(result.filename).toBe("blueprint-prod.yaml");
  });

  test("importBlueprint posts yaml and variables to the workspace import endpoint", async () => {
    const fakeResult = {
      workspace_id: "ws-1",
      tools_created: 1,
      knowledge_bases_created: 1,
      agents_created: 2,
      delegations_created: 1,
      triggers_created: 1,
      channels_created: 0,
      agent_ids: { coordinator: "a-1" },
    };
    const spy = respondWith(json(fakeResult, 201));

    const result = await api.importBlueprint({
      yaml: "version: '3.0'",
      variable_values: { KEY: "val" },
    });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/workspaces/import-blueprint");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      yaml: "version: '3.0'",
      variable_values: { KEY: "val" },
    });
    expect(result).toEqual(fakeResult);
  });

  test("importBlueprint forwards explicit workspace ID header when targeting another workspace", async () => {
    const fakeResult = {
      workspace_id: "ws-target-99",
      tools_created: 0,
      knowledge_bases_created: 0,
      agents_created: 1,
      delegations_created: 0,
      triggers_created: 0,
      channels_created: 0,
      agent_ids: { agent: "a-99" },
    };
    const spy = respondWith(json(fakeResult, 201));

    await api.importBlueprint(
      {
        yaml: "version: '3.0'",
        variable_values: {},
      },
      "ws-target-99",
    );

    const [, init] = spy.mock.calls[0];
    const headers = init?.headers as Record<string, string>;
    expect(headers["X-Workspace-ID"]).toBe("ws-target-99");
  });

  test("listTemplates fetches blueprints/templates with filter query parameters", async () => {
    const fakeTemplates = [
      {
        slug: "sdr-qualificacao-agendamento",
        title: "SDR B2B",
        summary: "Lead qual",
        category: "Vendas",
        difficulty: "Intermediário",
        estimated_setup_time: "5 minutos",
        required_integrations: ["HubSpot"],
        tags: ["vendas"],
      },
    ];
    const spy = respondWith(json({ items: fakeTemplates }));

    const result = await api.listTemplates({ category: "Vendas", search: "sdr" });

    const [url] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/blueprints/templates?category=Vendas&search=sdr");
    expect(result).toEqual(fakeTemplates);
  });

  test("getTemplate fetches template details by slug", async () => {
    const fakeDetail = {
      slug: "sdr-qualificacao-agendamento",
      title: "SDR B2B",
      summary: "Lead qual",
      category: "Vendas",
      difficulty: "Intermediário",
      estimated_setup_time: "5 minutos",
      required_integrations: ["HubSpot"],
      tags: ["vendas"],
      variables: [{ name: "KEY", required: true, secret: true }],
      blueprint: { version: "3.0" },
      raw_yaml: "version: '3.0'",
    };
    const spy = respondWith(json(fakeDetail));

    const result = await api.getTemplate("sdr-qualificacao-agendamento");

    const [url] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/blueprints/templates/sdr-qualificacao-agendamento");
    expect(result).toEqual(fakeDetail);
  });

  test("listWorkspaces returns array of workspaces", async () => {
    const fakeWorkspaces = [
      { id: "ws-1", slug: "default", name: "Default", status: "active" },
      { id: "ws-2", slug: "empresa-beta", name: "Empresa Beta", status: "active" },
    ];
    const spy = respondWith(json(fakeWorkspaces));

    const result = await api.listWorkspaces();

    const [url] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/workspaces");
    expect(result).toEqual(fakeWorkspaces);
  });

  test("createWorkspace posts name and slug", async () => {
    const created = { id: "ws-new", slug: "novo-tenant", name: "Novo Tenant", status: "active" };
    const spy = respondWith(json(created));

    const result = await api.createWorkspace({ name: "Novo Tenant", slug: "novo-tenant" });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/workspaces");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({ name: "Novo Tenant", slug: "novo-tenant" });
    expect(result).toEqual(created);
  });

  test("listChannels unwraps items from channel list response", async () => {
    const fakeChannels = [
      { id: "ch-1", name: "WhatsApp Suporte", type: "whatsapp", status: "active", mode: "autonomous" },
    ];
    const spy = respondWith(json({ items: fakeChannels }));

    const result = await api.listChannels();

    const [url] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/channels");
    expect(result).toEqual(fakeChannels);
  });

  test("createChannel posts channel payload", async () => {
    const created = { id: "ch-created", name: "Telegram Bot", type: "telegram", status: "active", mode: "autonomous" };
    const spy = respondWith(json(created));

    const payload = {
      name: "Telegram Bot",
      type: "telegram" as const,
      credentials: { bot_token: "123:abc" },
    };
    const result = await api.createChannel(payload);

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/channels");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual(payload);
    expect(result).toEqual(created);
  });

  test("updateChannel sends PATCH to channel resource", async () => {
    const updated = { id: "ch-1", name: "WhatsApp Sandbox", is_sandbox: true };
    const spy = respondWith(json(updated));

    const result = await api.updateChannel("ch-1", { is_sandbox: true });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/channels/ch-1");
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(init?.body as string)).toEqual({ is_sandbox: true });
    expect(result).toEqual(updated);
  });

  test("deleteChannel sends DELETE to channel resource", async () => {
    const spy = respondWith(new Response(null, { status: 204 }));

    await api.deleteChannel("ch-to-delete");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/channels/ch-to-delete");
    expect(init?.method).toBe("DELETE");
  });

  test("simulateChannelMessage sends POST to simulate endpoint with payload", async () => {
    const simulateResp = {
      status: "accepted",
      thread_id: "th-sim-1",
      message_id: "msg-sim-1",
      queued: true,
    };
    const spy = respondWith(json(simulateResp));

    const result = await api.simulateChannelMessage("ch-1", {
      external_contact_id: "+5511999998888",
      content: "Olá do teste",
      media_urls: ["https://media.test/audio.ogg"],
    });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/channels/ch-1/simulate");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      external_contact_id: "+5511999998888",
      content: "Olá do teste",
      media_urls: ["https://media.test/audio.ogg"],
      contact_metadata: {},
    });
    expect(result).toEqual(simulateResp);
  });

  test("listThreads unwraps threads with query params", async () => {
    const fakeThreads = [
      { id: "th-1", external_contact_id: "user-1", status: "open" },
    ];
    const spy = respondWith(json({ items: fakeThreads }));

    const result = await api.listThreads({ channel_id: "ch-1", status: "open" });

    const [url] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/threads?channel_id=ch-1&status=open");
    expect(result).toEqual(fakeThreads);
  });

  test("listThreadMessages fetches turns", async () => {
    const fakeMessages = [
      { id: "msg-1", direction: "inbound", content: "Olá" },
      { id: "msg-2", direction: "outbound", content: "Como posso ajudar?" },
    ];
    const spy = respondWith(json({ items: fakeMessages }));

    const result = await api.listThreadMessages("th-1", 20);

    const [url] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/threads/th-1/messages?limit=20");
    expect(result).toEqual(fakeMessages);
  });

  test("updateThreadStatus sends PATCH with new status", async () => {
    const updated = { id: "th-1", status: "closed" };
    const spy = respondWith(json(updated));

    const result = await api.updateThreadStatus("th-1", "closed");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/threads/th-1/status");
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(init?.body as string)).toEqual({ status: "closed" });
    expect(result).toEqual(updated);
  });

  test("assignThread sends POST with assigned_to", async () => {
    const updated = { id: "th-1", assigned_to: "human" };
    const spy = respondWith(json(updated));

    const result = await api.assignThread("th-1", "human");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/threads/th-1/assign");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({ assigned_to: "human" });
    expect(result).toEqual(updated);
  });

  test("replyThread sends POST with content and media_urls", async () => {
    const replyMsg = { id: "msg-op-1", role: "operator", content: "Resposta humana" };
    const spy = respondWith(json(replyMsg));

    const result = await api.replyThread("th-1", "Resposta humana", ["http://file.com"]);

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/threads/th-1/reply");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      content: "Resposta humana",
      media_urls: ["http://file.com"],
    });
    expect(result).toEqual(replyMsg);
  });

  test("listWorkspaceMembers sends GET to members endpoint", async () => {
    const members = [{ id: "mem-1", email: "alice@corp.com", role: "admin" }];
    const spy = respondWith(json(members));

    const result = await api.listWorkspaceMembers("ws-1");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/workspaces/ws-1/members");
    expect(init?.method).toBeUndefined();
    expect(result).toEqual(members);
  });

  test("inviteWorkspaceMember sends POST with email and role", async () => {
    const created = { id: "mem-2", email: "bob@corp.com", role: "builder" };
    const spy = respondWith(json(created, 201));

    const result = await api.inviteWorkspaceMember("ws-1", {
      email: "bob@corp.com",
      role: "builder",
    });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/workspaces/ws-1/members/invite");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({
      email: "bob@corp.com",
      role: "builder",
    });
    expect(result).toEqual(created);
  });

  test("updateWorkspaceMemberRole sends PATCH with role", async () => {
    const updated = { id: "mem-2", email: "bob@corp.com", role: "operator" };
    const spy = respondWith(json(updated));

    const result = await api.updateWorkspaceMemberRole("ws-1", "mem-2", "operator");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/workspaces/ws-1/members/mem-2");
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(init?.body as string)).toEqual({ role: "operator" });
    expect(result).toEqual(updated);
  });

  test("deleteWorkspaceMember sends DELETE to member resource", async () => {
    const spy = respondWith(new Response(null, { status: 204 }));

    const result = await api.deleteWorkspaceMember("ws-1", "mem-2");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/workspaces/ws-1/members/mem-2");
    expect(init?.method).toBe("DELETE");
    expect(result).toBeUndefined();
  });

  test("listArchitectSessions fetches /architect/sessions", async () => {
    const list = {
      items: [
        {
          id: "session-1",
          workspace_id: "ws-1",
          title: "Test Session",
          draft_yaml: null,
          created_at: "2026-09-20T00:00:00Z",
          updated_at: "2026-09-20T00:00:00Z",
        },
      ],
    };
    const spy = respondWith(Response.json(list));

    const result = await api.listArchitectSessions();

    const [url] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/architect/sessions");
    expect(result).toEqual(list);
  });

  test("createArchitectSession posts title to /architect/sessions", async () => {
    const created = {
      id: "session-new",
      workspace_id: "ws-1",
      title: "New Project",
      draft_yaml: null,
      created_at: "2026-09-20T00:00:00Z",
      updated_at: "2026-09-20T00:00:00Z",
    };
    const spy = respondWith(Response.json(created));

    const result = await api.createArchitectSession({ title: "New Project" });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/architect/sessions");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({ title: "New Project" });
    expect(result).toEqual(created);
  });

  test("getArchitectSession fetches session details with turns", async () => {
    const detail = {
      id: "session-1",
      workspace_id: "ws-1",
      title: "Test Session",
      draft_yaml: "version: '3.0'",
      messages: [{ role: "user", content: "Hi" }],
      created_at: "2026-09-20T00:00:00Z",
      updated_at: "2026-09-20T00:00:00Z",
    };
    const spy = respondWith(Response.json(detail));

    const result = await api.getArchitectSession("session-1");

    const [url] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/architect/sessions/session-1");
    expect(result).toEqual(detail);
  });

  test("patchArchitectSession sends title and draft_yaml", async () => {
    const updated = {
      id: "session-1",
      workspace_id: "ws-1",
      title: "Updated Title",
      draft_yaml: "version: '3.0'",
      created_at: "2026-09-20T00:00:00Z",
      updated_at: "2026-09-20T00:00:00Z",
    };
    const spy = respondWith(Response.json(updated));

    const result = await api.patchArchitectSession("session-1", {
      title: "Updated Title",
      draft_yaml: "version: '3.0'",
    });

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/architect/sessions/session-1");
    expect(init?.method).toBe("PATCH");
    expect(JSON.parse(init?.body as string)).toEqual({
      title: "Updated Title",
      draft_yaml: "version: '3.0'",
    });
    expect(result).toEqual(updated);
  });

  test("deleteArchitectSession sends DELETE", async () => {
    const spy = respondWith(new Response(null, { status: 204 }));

    const result = await api.deleteArchitectSession("session-1");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/architect/sessions/session-1");
    expect(init?.method).toBe("DELETE");
    expect(result).toBeUndefined();
  });

  test("chatArchitectSession posts message to session chat endpoint", async () => {
    const chatRes = {
      reply: "Here is the proposal",
      draft_yaml: "version: '3.0'",
      blueprint: { metadata: { name: "Test" } },
    };
    const spy = respondWith(Response.json(chatRes));

    const result = await api.chatArchitectSession("session-1", "Make me a customer support team");

    const [url, init] = spy.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/architect/sessions/session-1/chat");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(init?.body as string)).toEqual({ message: "Make me a customer support team" });
    expect(result).toEqual(chatRes);
  });
});

describe("run statuses", () => {
  test("the terminal ones are finished", () => {
    for (const status of ["succeeded", "failed", "exhausted", "cancelled"]) {
      expect(isRunFinished(status)).toBe(true);
    }
  });

  test("the live ones are not", () => {
    expect(isRunFinished("pending")).toBe(false);
    expect(isRunFinished("running")).toBe(false);
  });
});
