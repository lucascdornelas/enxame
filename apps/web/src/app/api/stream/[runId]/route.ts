/**
 * The browser's way into one run's event stream, and a route of its own rather than the
 * catch-all next door.
 *
 * `app/api/[...proxy]` would match this path too — Next prefers the more specific segment,
 * which is what makes this file win — but it must not serve it. That handler reads the
 * upstream body as text and answers when it is complete, which for a stream is when the run
 * ends: an operator would watch a blank page for ten minutes and then receive the whole
 * history at once, which is the opposite of the thing being built. Here the body is handed
 * over unread, so a frame reaches the browser when the API emits it.
 *
 * Two more things belong to this route and to no other:
 *
 * - **The status.** Passed on, because a 404 for a run that does not exist would otherwise
 *   arrive as a 200 with an empty stream, and an `EventSource` cannot tell that from a run
 *   that is merely quiet. It waits, silently, for ever.
 * - **`Last-Event-ID`.** A reconnecting `EventSource` sends it to *this* origin, not to the
 *   API, so without forwarding it the resumable stream the API built around the ordinal
 *   never resumes: every dropped connection replays the entire history instead of the tail.
 */

import { serverApiBase } from "@/lib/api";

// Nothing about this response can be computed ahead of time: it reads a request header and
// its body is a connection held open for the length of a run.
export const dynamic = "force-dynamic";

export async function GET(request: Request, ctx: RouteContext<"/api/stream/[runId]">) {
  const { runId } = await ctx.params;
  const lastEventId = request.headers.get("last-event-id");

  const upstream = await fetch(`${serverApiBase()}/runs/${encodeURIComponent(runId)}/events`, {
    headers: {
      accept: "text/event-stream",
      ...(lastEventId ? { "last-event-id": lastEventId } : {}),
    },
    cache: "no-store",
    // The reason a closed tab does not cost the API a Redis connection until the run ends.
    // Next aborts this signal when the browser hangs up; without passing it on, the upstream
    // request stays open with nobody reading it, and the API's subscription — which is only
    // reclaimed when its response finishes — stays checked out with it.
    signal: request.signal,
  });

  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      // From upstream, because this handler also carries the API's refusals: a 404 is
      // `application/json`, and labelling it `text/event-stream` would hand the browser a
      // JSON body to parse as frames.
      "content-type": upstream.headers.get("content-type") ?? "text/event-stream",
      // `no-transform` is the half that matters: a cache would not store this anyway, but a
      // proxy that re-encodes it can buffer it, and a buffered stream is a stream that
      // arrives all at once. `connection: keep-alive` — which the draft set — is hop-by-hop
      // and belongs to the server, which sets it correctly and ignores this.
      "cache-control": "no-cache, no-transform",
    },
  });
}
