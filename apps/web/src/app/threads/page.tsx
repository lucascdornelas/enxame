import { api, type Channel, type Thread } from "@/lib/api";

import { ThreadsInbox } from "./threads-inbox";

export const dynamic = "force-dynamic";

export default async function ThreadsPage() {
  const [initialThreads, channels, currentWorkspace]: [Thread[], Channel[], unknown] =
    await Promise.all([
      api.listThreads().catch(() => []),
      api.listChannels().catch(() => []),
      api.getCurrentWorkspace().catch(() => null),
    ]);

  const workspaceId =
    initialThreads[0]?.workspace_id ||
    (currentWorkspace && typeof currentWorkspace === "object" && "id" in currentWorkspace
      ? String((currentWorkspace as { id: string }).id)
      : undefined);

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <ThreadsInbox
        initialThreads={initialThreads}
        channels={channels}
        workspaceId={workspaceId}
      />
    </main>
  );
}
