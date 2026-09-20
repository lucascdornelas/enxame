import { api } from "@/lib/api";

import { ArchitectClient } from "./architect-client";

export const dynamic = "force-dynamic";

export default async function ArchitectPage() {
  const sessions = await api.listArchitectSessions().catch(() => ({ items: [] }));

  return (
    <main className="mx-auto h-[calc(100vh-4rem)] w-full max-w-[1600px] p-4">
      <ArchitectClient initialSessions={sessions.items} />
    </main>
  );
}
