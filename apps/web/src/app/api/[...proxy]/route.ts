/**
 * The browser's way into the API: everything under `/api/*` forwarded from the Node process.
 *
 * It exists because the browser cannot reach the API directly and must not try. `API_URL`
 * names a host on the compose network, it is not in the client bundle, and Phase 1 has no
 * authentication — so a page talking straight to `:8000` would need both a hostname that
 * resolves outside the network and the API's CORS list to name this origin. Same-origin
 * through here, and neither question comes up: Next to API is server to server, with no
 * `Origin` header and no preflight.
 *
 * The base is imported rather than read again from the environment. A fourth copy of
 * `process.env.API_URL ?? "http://localhost:8000"` was how the two halves of the design came
 * to disagree in the first place; `serverApiBase` is one definition, and it throws rather
 * than guessing if it is ever called from the wrong side.
 */

import { serverApiBase } from "@/lib/api";

/** The methods that never carry a body, and so must not be given one. */
const BODYLESS = new Set(["GET", "HEAD"]);

async function forward(request: Request, path: string[]): Promise<Response> {
  // From `request.url` rather than from a `searchParams` prop: this is the whole query
  // string, so `?agent_id=...` survives without this handler having to know which
  // parameters the API accepts.
  const { search } = new URL(request.url);
  const target = `${serverApiBase()}/${path.join("/")}${search}`;

  const upstream = await fetch(target, {
    method: request.method,
    headers: { "content-type": request.headers.get("content-type") ?? "application/json" },
    // Read as text rather than piped: a streamed body needs `duplex: "half"` and buys
    // nothing here, where every request is a form's worth of JSON. The empty string a
    // bodyless DELETE produces is dropped, because `content-length: 0` with a JSON content
    // type is a body as far as some servers are concerned.
    body: BODYLESS.has(request.method) ? undefined : (await request.text()) || undefined,
    cache: "no-store",
  });

  // `upstream.status` is passed on, and that is the point of writing this by hand: without
  // it a 404 or a 409 arrives as a 200 with the refusal in the body, and the client — which
  // decides on `response.ok` — reports success for a request the API rejected.
  return new Response(upstream.body, {
    status: upstream.status,
    headers: { "content-type": upstream.headers.get("content-type") ?? "application/json" },
  });
}

// One export per method the client actually calls. The alternative, a single handler
// re-exported under every verb, would answer 200 to a PUT this API has no route for, and
// Next's automatic 405 for an undeclared method is the better answer.
export async function GET(request: Request, ctx: RouteContext<"/api/[...proxy]">) {
  return forward(request, (await ctx.params).proxy);
}

export async function POST(request: Request, ctx: RouteContext<"/api/[...proxy]">) {
  return forward(request, (await ctx.params).proxy);
}

export async function DELETE(request: Request, ctx: RouteContext<"/api/[...proxy]">) {
  return forward(request, (await ctx.params).proxy);
}
