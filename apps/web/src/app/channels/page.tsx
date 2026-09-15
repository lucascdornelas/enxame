import { api, type Agent, type Channel } from "@/lib/api";

import { ChannelsManager } from "./channels-manager";

export const dynamic = "force-dynamic";

export default async function ChannelsPage() {
  const [initialChannels, agents]: [Channel[], Agent[]] = await Promise.all([
    api.listChannels().catch(() => []),
    api.listAgents().catch(() => []),
  ]);

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <ChannelsManager
        initialChannels={initialChannels}
        agents={agents}
      />
    </main>
  );
}
