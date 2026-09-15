import { api, type Channel, type Thread } from "@/lib/api";

import { ThreadsInbox } from "./threads-inbox";

export const dynamic = "force-dynamic";

export default async function ThreadsPage() {
  const [initialThreads, channels]: [Thread[], Channel[]] = await Promise.all([
    api.listThreads().catch(() => []),
    api.listChannels().catch(() => []),
  ]);

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <ThreadsInbox
        initialThreads={initialThreads}
        channels={channels}
      />
    </main>
  );
}
