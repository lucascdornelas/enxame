/**
 * The stream route, driven as a function rather than through a server.
 *
 * Everything asserted here is something the drafted handler got wrong, and every one of them
 * fails silently in a browser: a swallowed status shows an empty timeline instead of "no such
 * run", a dropped `Last-Event-ID` replays a whole history nobody notices being replayed, and a
 * body read to completion looks exactly like a run that is taking a long time. None of it
 * needs Next: a route handler takes a `Request` and returns a `Response`, and the context is
 * an object with a promise in it.
 */

import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { GET } from "./route";

const RUN_ID = "0192f0c0-0000-7000-8000-0000000000c1";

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

/** The second argument Next passes, which is only ever a promise of the matched segments. */
function context(runId = RUN_ID) {
  return { params: Promise.resolve({ runId }) } as Parameters<typeof GET>[1];
}

function ask(headers: HeadersInit = {}) {
  return new Request(`http://localhost:3000/api/stream/${RUN_ID}`, { headers });
}

describe("what is asked of the API", () => {
  test("the run's event path, under the server base", async () => {
    const spy = respondWith(frames(""));

    await GET(ask(), context());

    expect(spy.mock.calls[0][0]).toBe(`http://api:8000/api/v1/runs/${RUN_ID}/events`);
  });

  test("a run id that is not a UUID cannot escape its segment", async () => {
    const spy = respondWith(frames(""));

    await GET(ask(), context("../../agents"));

    expect(spy.mock.calls[0][0]).toBe("http://api:8000/api/v1/runs/..%2F..%2Fagents/events");
  });

  test("the resumption header the browser sent here is forwarded", async () => {
    // A reconnecting `EventSource` sends it to this origin, not to the API. Dropped, the
    // resumable stream never resumes and every reconnection replays the whole run.
    const spy = respondWith(frames(""));

    await GET(ask({ "last-event-id": "12" }), context());

    expect(spy.mock.calls[0][1]?.headers).toMatchObject({ "last-event-id": "12" });
  });

  test("a first connection sends no resumption header at all", async () => {
    // Not an empty one: `_resume_from` reads `""` as zero, but a header the client never
    // sent is not a header this route may invent.
    const spy = respondWith(frames(""));

    await GET(ask(), context());

    expect(spy.mock.calls[0][1]?.headers).toEqual({ accept: "text/event-stream" });
  });

  test("the browser hanging up aborts the request to the API", async () => {
    // Without it the API keeps a Redis subscription checked out for a tab that is gone,
    // until the run it was watching ends.
    const spy = respondWith(frames(""));
    const request = ask();

    await GET(request, context());

    expect(spy.mock.calls[0][1]?.signal).toBe(request.signal);
  });
});

describe("what is handed back", () => {
  test("the API's status, so a missing run is not an empty stream", async () => {
    respondWith(
      new Response(JSON.stringify({ detail: "run not found" }), {
        status: 404,
        headers: { "content-type": "application/json" },
      }),
    );

    const response = await GET(ask(), context());

    expect(response.status).toBe(404);
    expect(response.headers.get("content-type")).toBe("application/json");
    await expect(response.json()).resolves.toEqual({ detail: "run not found" });
  });

  test("the event stream's content type", async () => {
    respondWith(frames("event: step\n"));

    const response = await GET(ask(), context());

    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toBe("text/event-stream");
    expect(response.headers.get("cache-control")).toBe("no-cache, no-transform");
  });

  test("frames arrive while the run is still going", async () => {
    // The claim the whole route exists for. A handler that read the body to completion —
    // which is what the catch-all proxy does — would not answer until the run ended, and a
    // stream held back to the end is indistinguishable from a run that produced nothing.
    let push: (chunk: string) => void = () => {};
    const open = new ReadableStream<Uint8Array>({
      start(controller) {
        push = (chunk) => controller.enqueue(new TextEncoder().encode(chunk));
      },
    });
    respondWith(frames(open));

    const response = await GET(ask(), context());
    push("event: step\ndata: {}\n\n");
    const first = await response.body!.getReader().read();

    // Read before anything closed the upstream stream: the run is still going.
    expect(new TextDecoder().decode(first.value)).toContain("event: step");
  });
});
