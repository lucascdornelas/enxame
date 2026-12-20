import { api, type Channel } from "@/lib/api";

import { ChannelSimulator } from "./channel-simulator";

export const dynamic = "force-dynamic";

interface SimulatorPageProps {
  searchParams: Promise<{
    channelId?: string;
    contactId?: string;
    agentId?: string;
  }>;
}

export default async function SimulatorPage({ searchParams }: SimulatorPageProps) {
  const params = await searchParams;
  const [channels, currentWorkspace] = await Promise.all([
    api.listChannels().catch(() => [] as Channel[]),
    api.getCurrentWorkspace().catch(() => null),
  ]);

  const workspaceId =
    currentWorkspace && typeof currentWorkspace === "object" && "id" in currentWorkspace
      ? String((currentWorkspace as { id: string }).id)
      : undefined;

  return (
    <main className="mx-auto w-full max-w-6xl px-4 sm:px-6 py-8">
      <ChannelSimulator
        channels={channels}
        initialChannelId={params.channelId}
        initialContactId={params.contactId}
        initialAgentId={params.agentId}
        workspaceId={workspaceId}
      />
    </main>
  );
}
