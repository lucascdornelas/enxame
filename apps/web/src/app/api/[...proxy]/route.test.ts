/**
 * The proxy, driven as a function rather than through a server.
 *
 * Written for one defect and kept for the rest of them. `await request.text()` decodes bytes
 * as UTF-8, so a PDF forwarded through it arrives at the API with every byte outside the
 * ASCII range replaced — a corrupt file that uploads successfully, ingests successfully, and
 * produces chunks of replacement characters. And the fixed `content-type` discarded the
 * multipart boundary, without which the API cannot find the parts at all.
 *
 * Neither failure is visible from the browser. The upload returns 202.
 */

import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { DELETE, GET, PATCH, POST } from "./route";

const API_URL = process.env.API_URL;

beforeEach(() => {
  process.env.API_URL = "http://api:8000";
});

afterEach(() => {
  vi.unstubAllGlobals();
  if (API_URL === undefined) delete process.env.API_URL;
  else process.env.API_URL = API_URL;
});

/** Answer the next `fetch` with this response, and hand back the spy that recorded it. */
function respondWith(response = new Response("{}", { headers: { "content-type": "application/json" } })) {
  const spy = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => response);
  vi.stubGlobal("fetch", spy);
  return spy;
}

/** The second argument Next passes: a promise of the matched segments. */
function context(...segments: string[]) {
  return { params: Promise.resolve({ proxy: segments }) } as Parameters<typeof POST>[1];
}

function init(spy: ReturnType<typeof respondWith>): RequestInit {
  return spy.mock.calls[0][1] ?? {};
}

describe("what reaches the API", () => {
  test("the path and the whole query string", async () => {
    const spy = respondWith();

    await GET(new Request("http://localhost:3000/api/runs?agent_id=7&limit=5"), context("runs"));

    expect(spy.mock.calls[0][0]).toBe("http://api:8000/api/v1/runs?agent_id=7&limit=5");
  });

  test("a JSON body, unchanged", async () => {
    const spy = respondWith();

    await POST(
      new Request("http://localhost:3000/api/tools", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name: "get_order" }),
      }),
      context("tools"),
    );

    // Read back from the bytes, because bytes are what the proxy forwards for every body:
    // one path for JSON and files alike, rather than a branch that has to guess which is
    // which from a header the client chose.
    expect(text(init(spy).body as ArrayBuffer)).toBe('{"name":"get_order"}');
    expect(headerOf(spy, "content-type")).toBe("application/json");
  });

  test("a partial edit, under its own verb", async () => {
    // Every edit the interface makes to something that already exists is a PATCH: archiving
    // an agent, disabling a trigger, renaming a tool, repointing a base. A verb this file
    // does not export is answered by Next's own 405 before `forward` runs, so the request
    // never reaches the API — and the client reports a refusal the API never made, with no
    // `detail` to explain it because Next's 405 has no body.
    const spy = respondWith();

    await PATCH(
      new Request("http://localhost:3000/api/agents/abc", {
        method: "PATCH",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ status: "archived" }),
      }),
      context("agents", "abc"),
    );

    expect(spy.mock.calls[0][0]).toBe("http://api:8000/api/v1/agents/abc");
    expect(init(spy).method).toBe("PATCH");
    expect(text(init(spy).body as ArrayBuffer)).toBe('{"status":"archived"}');
  });

  test("a bodyless method carries no body", async () => {
    // `content-length: 0` with a JSON content type is a body as far as some servers are
    // concerned, and a DELETE that carries one is refused by others.
    const spy = respondWith(new Response(null, { status: 204 }));

    await DELETE(
      new Request("http://localhost:3000/api/tools/abc", { method: "DELETE" }),
      context("tools", "abc"),
    );

    expect(init(spy).body).toBeUndefined();
  });
});

describe("a body that is not text", () => {
  /** Bytes that are not valid UTF-8 — the first four of any PDF, plus a stray high byte. */
  const PDF = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x2d, 0x31, 0x2e, 0x37, 0x0a, 0xe2, 0xe3]);

  function multipart(body: BodyInit, boundary = "----formdata-enxame-42") {
    return new Request("http://localhost:3000/api/knowledge-bases/kb-1/documents", {
      method: "POST",
      headers: { "content-type": `multipart/form-data; boundary=${boundary}` },
      body,
    });
  }

  test("every byte survives", async () => {
    // The defect this file exists for. Read as text, 0xe2 0xe3 decode to U+FFFD and the file
    // that reaches the API is not the file the operator chose — but the upload answers 202,
    // the ingestion runs, and the chunks are full of replacement characters.
    const spy = respondWith();

    await POST(multipart(PDF), context("knowledge-bases", "kb-1", "documents"));

    const forwarded = new Uint8Array(init(spy).body as ArrayBuffer);
    expect(Array.from(forwarded)).toEqual(Array.from(PDF));
  });

  test("the content type is passed on verbatim, boundary and all", async () => {
    // Without the boundary the API has a multipart body it cannot split into parts: the
    // upload fails at the far end, for a reason that names nothing the operator did.
    const spy = respondWith();

    await POST(multipart(PDF), context("knowledge-bases", "kb-1", "documents"));

    expect(headerOf(spy, "content-type")).toBe("multipart/form-data; boundary=----formdata-enxame-42");
  });

  test("a request with no content type at all still forwards its bytes", async () => {
    const spy = respondWith();
    const request = new Request("http://localhost:3000/api/knowledge-bases/kb-1/documents", {
      method: "POST",
      body: PDF,
    });
    request.headers.delete("content-type");

    await POST(request, context("knowledge-bases", "kb-1", "documents"));

    expect(new Uint8Array(init(spy).body as ArrayBuffer).length).toBe(PDF.length);
  });
});

describe("what comes back", () => {
  test("the API's status, not a 200", async () => {
    // Without this a 409 arrives as a 200 with the refusal in the body, and the client —
    // which decides on `response.ok` — reports success for a request the API rejected.
    respondWith(new Response('{"detail":"in use"}', { status: 409 }));

    const response = await DELETE(
      new Request("http://localhost:3000/api/knowledge-bases/kb-1", { method: "DELETE" }),
      context("knowledge-bases", "kb-1"),
    );

    expect(response.status).toBe(409);
    expect(await response.text()).toBe('{"detail":"in use"}');
  });

  test("a 204 stays empty", async () => {
    respondWith(new Response(null, { status: 204 }));

    const response = await DELETE(
      new Request("http://localhost:3000/api/tools/abc", { method: "DELETE" }),
      context("tools", "abc"),
    );

    expect(response.status).toBe(204);
  });

  test("content-disposition is passed through when present", async () => {
    respondWith(
      new Response("version: '3.0'", {
        status: 200,
        headers: {
          "content-type": "application/x-yaml",
          "content-disposition": 'attachment; filename="blueprint-default.yaml"',
        },
      }),
    );

    const response = await GET(
      new Request("http://localhost:3000/api/workspaces/export-blueprint"),
      context("workspaces", "export-blueprint"),
    );

    expect(response.status).toBe(200);
    expect(response.headers.get("content-disposition")).toBe(
      'attachment; filename="blueprint-default.yaml"',
    );
  });

  test("injects X-Workspace-ID header from enxame_workspace_id cookie", async () => {
    const spy = respondWith();

    await GET(
      new Request("http://localhost:3000/api/agents", {
        headers: {
          cookie: "theme=dark; enxame_workspace_id=ws-tenant-123; locale=pt-BR",
        },
      }),
      context("agents"),
    );

    expect(headerOf(spy, "x-workspace-id")).toBe("ws-tenant-123");
  });

  test("passes explicit x-workspace-id header when supplied", async () => {
    const spy = respondWith();

    await GET(
      new Request("http://localhost:3000/api/tools", {
        headers: {
          "x-workspace-id": "ws-explicit-999",
        },
      }),
      context("tools"),
    );

    expect(headerOf(spy, "x-workspace-id")).toBe("ws-explicit-999");
  });

  test("passes explicit authorization header when supplied", async () => {
    const spy = respondWith();

    await GET(
      new Request("http://localhost:3000/api/auth/me", {
        headers: {
          authorization: "Bearer my-jwt-token",
        },
      }),
      context("auth", "me"),
    );

    expect(headerOf(spy, "authorization")).toBe("Bearer my-jwt-token");
  });

  test("forwards authorization from enxame_token cookie", async () => {
    const spy = respondWith();

    await GET(
      new Request("http://localhost:3000/api/auth/me", {
        headers: {
          cookie: "enxame_token=cookie-token-123; other=val",
        },
      }),
      context("auth", "me"),
    );

    expect(headerOf(spy, "authorization")).toBe("Bearer cookie-token-123");
  });

  test("omits X-Workspace-ID when no cookie or header is present", async () => {
    const spy = respondWith();

    await GET(new Request("http://localhost:3000/api/agents"), context("agents"));

    expect(headerOf(spy, "x-workspace-id")).toBeNull();
  });
});

function headerOf(spy: ReturnType<typeof respondWith>, name: string): string | null {
  return new Headers(init(spy).headers).get(name);
}

function text(body: ArrayBuffer): string {
  return new TextDecoder().decode(body);
}
