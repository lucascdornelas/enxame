import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { api, type ContactMemory } from "@/lib/api";

import { ContactMemoriesManager } from "./contact-memories-manager";

export const dynamic = "force-dynamic";

export default async function ContactsPage({
  searchParams,
}: {
  searchParams: Promise<{ contact?: string }>;
}) {
  const params = await searchParams;
  const initialContactId = typeof params.contact === "string" ? params.contact.trim() : "";
  const { dictionary } = await messages();
  const say = (key: Parameters<typeof t>[1]) => t(dictionary, key);

  let initialMemories: ContactMemory[] = [];
  if (initialContactId) {
    try {
      initialMemories = await api.listContactMemories(initialContactId);
    } catch {
      initialMemories = [];
    }
  }

  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">{say("contacts.title")}</h1>
      <p className="mt-1 mb-8 text-sm text-muted-foreground">{say("contacts.description")}</p>

      <ContactMemoriesManager
        initialContactId={initialContactId}
        initialMemories={initialMemories}
      />
    </main>
  );
}
