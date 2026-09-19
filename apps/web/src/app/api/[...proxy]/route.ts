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

/**
 * The request's body as bytes — never as text.
 *
 * `await request.text()` decodes as UTF-8, which is lossless only for text. A PDF read that
 * way comes out with every byte outside the ASCII range replaced by U+FFFD, and nothing
 * reports it: the upload answers 202, the ingestion runs, and the base fills with chunks of
 * replacement characters. One path for JSON and files alike, because the alternative is a
 * branch that decides which is which from a header the client chose.
 *
 * Buffered rather than piped: streaming a body through `fetch` needs `duplex: "half"`, and
 * these are bounded by the API's own upload ceiling — see `DOCUMENT_MAX_BYTES`.
 *
 * An empty body becomes `undefined`, because `content-length: 0` with a content type is a
 * body as far as some servers are concerned, and a DELETE that carries one is refused.
 */
async function body(request: Request): Promise<ArrayBuffer | undefined> {
  if (BODYLESS.has(request.method)) return undefined;
  const bytes = await request.arrayBuffer();
  return bytes.byteLength > 0 ? bytes : undefined;
}

export function extractWorkspaceId(request: Request): string | undefined {
  const explicit = request.headers.get("x-workspace-id");
  if (explicit) return explicit;
  const cookieHeader = request.headers.get("cookie");
  if (!cookieHeader) return undefined;
  const match = cookieHeader.match(/(?:^|;\s*)enxame_workspace_id=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : undefined;
}

export function extractAuthToken(request: Request): string | undefined {
  const explicit = request.headers.get("authorization");
  if (explicit) return explicit;
  const cookieHeader = request.headers.get("cookie");
  if (!cookieHeader) return undefined;
  const match = cookieHeader.match(/(?:^|;\s*)enxame_token=([^;]+)/);
  return match ? `Bearer ${decodeURIComponent(match[1])}` : undefined;
}

async function forward(request: Request, path: string[]): Promise<Response> {
  // From `request.url` rather than from a `searchParams` prop: this is the whole query
  // string, so `?agent_id=...` survives without this handler having to know which
  // parameters the API accepts.
  const { search } = new URL(request.url);
  const target = `${serverApiBase()}/${path.join("/")}${search}`;

  const upstreamHeaders: Record<string, string> = {
    "content-type": request.headers.get("content-type") ?? "application/json",
  };
  const workspaceId = extractWorkspaceId(request);
  if (workspaceId) {
    upstreamHeaders["X-Workspace-ID"] = workspaceId;
  }
  const authToken = extractAuthToken(request);
  if (authToken) {
    upstreamHeaders["authorization"] = authToken;
  }

  const upstream = await fetch(target, {
    method: request.method,
    // Passed on as it arrived. A multipart body's `content-type` carries the boundary the
    // API needs to split it into parts, and a value invented here would leave it with a body
    // it cannot read. The fallback is for a request that declared nothing at all.
    headers: upstreamHeaders,
    body: await body(request),
    cache: "no-store",
  });

  // `upstream.status` is passed on, and that is the point of writing this by hand: without
  // it a 404 or a 409 arrives as a 200 with the refusal in the body, and the client — which
  // decides on `response.ok` — reports success for a request the API rejected.
  const responseHeaders: Record<string, string> = {
    "content-type": upstream.headers.get("content-type") ?? "application/json",
  };
  const disposition = upstream.headers.get("content-disposition");
  if (disposition) {
    responseHeaders["content-disposition"] = disposition;
  }

  return new Response(upstream.body, {
    status: upstream.status,
    headers: responseHeaders,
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

export async function PATCH(request: Request, ctx: RouteContext<"/api/[...proxy]">) {
  return forward(request, (await ctx.params).proxy);
}

export async function DELETE(request: Request, ctx: RouteContext<"/api/[...proxy]">) {
  return forward(request, (await ctx.params).proxy);
}
