import { describe, expect, test } from "vitest";

import type { ContactMemory } from "./api";
import {
  categoryBadgeClass,
  filterMemoriesByCategory,
} from "./contacts";

describe("contacts lib", () => {
  const mockMemories: ContactMemory[] = [
    {
      id: "1",
      workspace_id: "ws-1",
      external_contact_id: "user-1",
      channel_id: null,
      fact: "Fact 1",
      category: "preference",
      source_run_id: null,
      created_at: "2026-09-13T12:00:00Z",
      updated_at: "2026-09-13T12:00:00Z",
    },
    {
      id: "2",
      workspace_id: "ws-1",
      external_contact_id: "user-1",
      channel_id: null,
      fact: "Fact 2",
      category: "context",
      source_run_id: null,
      created_at: "2026-09-13T12:00:00Z",
      updated_at: "2026-09-13T12:00:00Z",
    },
    {
      id: "3",
      workspace_id: "ws-1",
      external_contact_id: "user-1",
      channel_id: null,
      fact: "Fact 3",
      category: "constraint",
      source_run_id: null,
      created_at: "2026-09-13T12:00:00Z",
      updated_at: "2026-09-13T12:00:00Z",
    },
  ];

  test("filterMemoriesByCategory returns all when no category or 'all'", () => {
    expect(filterMemoriesByCategory(mockMemories, undefined)).toHaveLength(3);
    expect(filterMemoriesByCategory(mockMemories, "all")).toHaveLength(3);
  });

  test("filterMemoriesByCategory filters by category", () => {
    const pref = filterMemoriesByCategory(mockMemories, "preference");
    expect(pref).toHaveLength(1);
    expect(pref[0].id).toBe("1");

    const ctx = filterMemoriesByCategory(mockMemories, "context");
    expect(ctx).toHaveLength(1);
    expect(ctx[0].id).toBe("2");

    const constr = filterMemoriesByCategory(mockMemories, "constraint");
    expect(constr).toHaveLength(1);
    expect(constr[0].id).toBe("3");
  });

  test("categoryBadgeClass returns valid tailwind classes for each category", () => {
    expect(categoryBadgeClass("preference")).toContain("purple");
    expect(categoryBadgeClass("context")).toContain("blue");
    expect(categoryBadgeClass("constraint")).toContain("amber");
  });
});
