/**
 * Types and formatting utilities for Contact Memories.
 */

import type { MessageKey } from "@/i18n/dictionaries";

import type { ContactMemory, ContactMemoryCategory } from "./api";

export const CONTACT_CATEGORIES: ContactMemoryCategory[] = [
  "preference",
  "context",
  "constraint",
];

export const CATEGORY_LABEL_KEYS: Record<ContactMemoryCategory, MessageKey> = {
  preference: "contacts.category.preference",
  context: "contacts.category.context",
  constraint: "contacts.category.constraint",
};

export function categoryBadgeClass(category: ContactMemoryCategory): string {
  switch (category) {
    case "preference":
      return "border-purple-500/30 bg-purple-500/10 text-purple-700 dark:text-purple-300";
    case "context":
      return "border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300";
    case "constraint":
      return "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300";
  }
}

export function filterMemoriesByCategory(
  memories: ContactMemory[],
  category?: ContactMemoryCategory | "all",
): ContactMemory[] {
  if (!category || category === "all") {
    return memories;
  }
  return memories.filter((m) => m.category === category);
}
