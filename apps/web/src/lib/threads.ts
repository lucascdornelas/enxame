import type { ChannelMode, MessageDirection, Thread } from "@/lib/api";

/**
 * Returns human-readable contact display:
 * preferred name from contact_metadata if present, else fallback to external_contact_id.
 */
export function formatThreadContact(thread: Thread): string {
  const metadata = thread.contact_metadata;
  if (metadata && typeof metadata === "object") {
    const name = (metadata as Record<string, unknown>).name;
    if (typeof name === "string" && name.trim()) {
      return name.trim();
    }
  }
  return thread.external_contact_id;
}

/**
 * Filters thread list by search query (matching name or external contact id)
 * and optional channelId.
 */
export function filterThreads(
  threads: Thread[],
  searchQuery: string,
  channelFilter?: string,
): Thread[] {
  const query = searchQuery.trim().toLowerCase();
  return threads.filter((thread) => {
    if (channelFilter && channelFilter !== "all" && thread.channel_id !== channelFilter) {
      return false;
    }
    if (!query) return true;

    const contactName = formatThreadContact(thread).toLowerCase();
    const contactId = thread.external_contact_id.toLowerCase();
    return contactName.includes(query) || contactId.includes(query);
  });
}

/**
 * Determines whether an outbound response represents a private draft note (pilot mode)
 * rather than a public customer message.
 */
export function isInternalPilotNote(
  channelMode: ChannelMode | string | undefined,
  direction: MessageDirection | string,
): boolean {
  return direction === "outbound" && channelMode === "draft_internal_note";
}
