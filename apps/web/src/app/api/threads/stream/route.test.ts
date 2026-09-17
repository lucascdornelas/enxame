import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { GET } from "./route";

const API_URL = process.env.API_URL;

beforeEach(() => {
  process.env.API_URL = "http://api:8000";
});

afterEach(() => {
  vi.unstubAllGlobals();
  if (API_URL === undefined) delete process.env.API_URL;
  else process.env.API_URL = API_URL;
});

function respondWith(response: Response) {
  const spy = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => response);
  vi.stubGlobal("fetch", spy);
  return spy;
}

function frames(body: BodyInit, init: ResponseInit = {}) {
  return new Response(body, {
    headers: { "content-type": "text/event-stream" },
    ...init,
  });
}

function ask(url = "http://localhost:3000/api/threads/stream", headers: HeadersInit = {}) {
  return new Request(url, { headers });
}

describe("GET /api/threads/stream", () => {
  test("forwards to backend threads/stream with accept header", async () => {
    const spy = respondWith(frames("event: ping\ndata: connected\n\n"));

    const response = await GET(ask());

    expect(spy.mock.calls[0][0]).toBe("http://api:8000/api/v1/threads/stream");
    expect(spy.mock.calls[0][1]?.headers).toMatchObject({ accept: "text/event-stream" });
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("text/event-stream");
    expect(response.headers.get("cache-control")).toBe("no-cache, no-transform");
  });

  test("forwards workspace header and search params", async () => {
    const spy = respondWith(frames(""));

    await GET(
      ask("http://localhost:3000/api/threads/stream?workspace_id=ws-test", {
        "x-workspace-id": "ws-test",
      }),
    );

    expect(spy.mock.calls[0][0]).toBe("http://api:8000/api/v1/threads/stream?workspace_id=ws-test");
    expect(spy.mock.calls[0][1]?.headers).toMatchObject({
      accept: "text/event-stream",
      "X-Workspace-ID": "ws-test",
    });
  });

  test("passes through abort signal", async () => {
    const spy = respondWith(frames(""));
    const request = ask();

    await GET(request);

    expect(spy.mock.calls[0][1]?.signal).toBe(request.signal);
  });
});
