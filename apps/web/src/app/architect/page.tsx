import { api, type TemplateDetail } from "@/lib/api";

import { ArchitectClient } from "./architect-client";

export const dynamic = "force-dynamic";

export interface ArchitectPageProps {
  searchParams?: Promise<{ template?: string }>;
}

export default async function ArchitectPage({ searchParams }: ArchitectPageProps) {
  const [sessions, params] = await Promise.all([
    api.listArchitectSessions().catch(() => ({ items: [] })),
    searchParams ? searchParams : Promise.resolve(undefined),
  ]);

  let initialTemplate: TemplateDetail | null = null;
  if (params?.template) {
    try {
      initialTemplate = await api.getTemplate(params.template);
    } catch {
      initialTemplate = null;
    }
  }

  return (
    <main className="mx-auto h-[calc(100vh-4rem)] w-full max-w-[1600px] p-4">
      <ArchitectClient
        initialSessions={sessions.items}
        initialTemplate={initialTemplate}
      />
    </main>
  );
}
