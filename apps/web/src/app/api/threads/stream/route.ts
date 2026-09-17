import { extractWorkspaceId } from "@/app/api/[...proxy]/route";
import { serverApiBase } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const { search, searchParams } = new URL(request.url);
  const workspaceId =
    extractWorkspaceId(request) || searchParams.get("workspace_id") || undefined;

  const upstreamHeaders: Record<string, string> = {
    accept: "text/event-stream",
  };
  if (workspaceId) {
    upstreamHeaders["X-Workspace-ID"] = workspaceId;
  }

  const upstream = await fetch(`${serverApiBase()}/threads/stream${search}`, {
    headers: upstreamHeaders,
    cache: "no-store",
    signal: request.signal,
  });

  return new Response(upstream.body, {
    status: upstream.status,
    headers: {
      "content-type": upstream.headers.get("content-type") ?? "text/event-stream",
      "cache-control": "no-cache, no-transform",
    },
  });
}
