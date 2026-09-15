import { describe, expect, it } from "vitest";

import type { Thread } from "@/lib/api";
import {
  filterThreads,
  formatThreadContact,
  isInternalPilotNote,
} from "./threads";

describe("threads helpers", () => {
  const sampleThreads: Thread[] = [
    {
      id: "th-1",
      workspace_id: "ws-1",
      channel_id: "ch-wa",
      external_contact_id: "+5511999999999",
      contact_metadata: { name: "Maria Silva" },
      status: "open",
      last_message_at: "2026-09-15T12:00:00Z",
      created_at: "2026-09-15T11:00:00Z",
      updated_at: "2026-09-15T12:00:00Z",
    },
    {
      id: "th-2",
      workspace_id: "ws-1",
      channel_id: "ch-tg",
      external_contact_id: "tg-user-987",
      contact_metadata: {},
      status: "closed",
      last_message_at: "2026-09-14T10:00:00Z",
      created_at: "2026-09-14T09:00:00Z",
      updated_at: "2026-09-14T10:00:00Z",
    },
  ];

  describe("formatThreadContact", () => {
    it("returns name from contact metadata when present", () => {
      expect(formatThreadContact(sampleThreads[0])).toBe("Maria Silva");
    });

    it("falls back to external contact id when name is absent", () => {
      expect(formatThreadContact(sampleThreads[1])).toBe("tg-user-987");
    });
  });

  describe("filterThreads", () => {
    it("filters by contact id or metadata name matching query", () => {
      const matchName = filterThreads(sampleThreads, "maria");
      expect(matchName).toHaveLength(1);
      expect(matchName[0].id).toBe("th-1");

      const matchId = filterThreads(sampleThreads, "987");
      expect(matchId).toHaveLength(1);
      expect(matchId[0].id).toBe("th-2");
    });

    it("filters by channelId", () => {
      const waOnly = filterThreads(sampleThreads, "", "ch-wa");
      expect(waOnly).toHaveLength(1);
      expect(waOnly[0].id).toBe("th-1");
    });
  });

  describe("isInternalPilotNote", () => {
    it("identifies pilot mode messages correctly", () => {
      expect(isInternalPilotNote("draft_internal_note", "outbound")).toBe(true);
      expect(isInternalPilotNote("autonomous", "outbound")).toBe(false);
      expect(isInternalPilotNote("draft_internal_note", "inbound")).toBe(false);
    });
  });
});
