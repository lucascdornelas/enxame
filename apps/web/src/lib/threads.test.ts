import { describe, expect, it } from "vitest";

import type { Thread } from "@/lib/api";
import {
  bumpThreadToTop,
  calculateBackoffDelay,
  filterThreads,
  formatThreadContact,
  isInternalPilotNote,
  parseThreadEvent,
  threadMessageFromEvent,
  ThreadEventSubscriber,
  type ThreadEvent,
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
      assigned_to: "agent",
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
      assigned_to: "human",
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

  describe("calculateBackoffDelay", () => {
    it("calculates exponential delays with cap", () => {
      expect(calculateBackoffDelay(0, 1000, 30000)).toBe(1000);
      expect(calculateBackoffDelay(1, 1000, 30000)).toBe(2000);
      expect(calculateBackoffDelay(2, 1000, 30000)).toBe(4000);
      expect(calculateBackoffDelay(3, 1000, 30000)).toBe(8000);
      expect(calculateBackoffDelay(10, 1000, 30000)).toBe(30000);
    });
  });

  describe("parseThreadEvent", () => {
    it("parses valid thread event JSON", () => {
      const json = JSON.stringify({
        type: "message_created",
        workspace_id: "ws-1",
        thread_id: "th-1",
        direction: "inbound",
        content_snippet: "Hello",
      });
      const parsed = parseThreadEvent(json);
      expect(parsed).not.toBeNull();
      expect(parsed?.type).toBe("message_created");
      expect(parsed?.thread_id).toBe("th-1");
    });

    it("returns null on malformed JSON", () => {
      expect(parseThreadEvent("invalid-json")).toBeNull();
      expect(parseThreadEvent("")).toBeNull();
    });
  });

  describe("threadMessageFromEvent", () => {
    it("preserves operator role for outbound turns", () => {
      const event: ThreadEvent = {
        type: "message_created",
        workspace_id: "ws-1",
        thread_id: "th-1",
        message_id: "msg-op-1",
        direction: "outbound",
        role: "operator",
        content: "Olá pelo operador",
      };
      const msg = threadMessageFromEvent(event);
      expect(msg.role).toBe("operator");
      expect(msg.direction).toBe("outbound");
      expect(msg.content).toBe("Olá pelo operador");
    });

    it("preserves system role for timeline markers", () => {
      const event: ThreadEvent = {
        type: "message_created",
        workspace_id: "ws-1",
        thread_id: "th-1",
        message_id: "msg-sys-1",
        direction: "outbound",
        role: "system",
        content: "Conversation assigned to human operator",
      };
      const msg = threadMessageFromEvent(event);
      expect(msg.role).toBe("system");
    });
  });

  describe("bumpThreadToTop", () => {
    it("repositions updated thread to the top and updates timestamp", () => {
      const updated = bumpThreadToTop(sampleThreads, "th-2", {
        last_message_at: "2026-09-16T15:00:00Z",
      });
      expect(updated[0].id).toBe("th-2");
      expect(updated[0].last_message_at).toBe("2026-09-16T15:00:00Z");
      expect(updated[1].id).toBe("th-1");
    });

    it("prepends new thread if not in existing list", () => {
      const newThread: Thread = {
        id: "th-3",
        workspace_id: "ws-1",
        channel_id: "ch-wa",
        external_contact_id: "+5511988887777",
        contact_metadata: {},
        status: "open",
        assigned_to: "agent",
        last_message_at: "2026-09-16T15:00:00Z",
        created_at: "2026-09-16T15:00:00Z",
        updated_at: "2026-09-16T15:00:00Z",
      };
      const updated = bumpThreadToTop(sampleThreads, "th-3", newThread);
      expect(updated).toHaveLength(3);
      expect(updated[0].id).toBe("th-3");
      expect(updated[0].assigned_to).toBe("agent");
    });

    it("updates assigned_to when provided in updates", () => {
      const updated = bumpThreadToTop(sampleThreads, "th-1", {
        assigned_to: "human",
      });
      expect(updated[0].id).toBe("th-1");
      expect(updated[0].assigned_to).toBe("human");
    });
  });

  describe("ThreadEventSubscriber", () => {
    class MockEventSource {
      url: string;
      listeners: Record<string, ((ev: Event | MessageEvent) => void)[]> = {};
      readyState = 0;
      onopen: (() => void) | null = null;
      onerror: ((err: Event) => void) | null = null;
      closed = false;

      constructor(url: string) {
        this.url = url;
      }

      addEventListener(type: string, listener: (ev: Event | MessageEvent) => void) {
        this.listeners[type] = this.listeners[type] || [];
        this.listeners[type].push(listener);
      }

      removeEventListener(type: string, listener: (ev: Event | MessageEvent) => void) {
        if (this.listeners[type]) {
          this.listeners[type] = this.listeners[type].filter((l) => l !== listener);
        }
      }

      emit(type: string, data: string) {
        const list = this.listeners[type] || [];
        const event = { data } as MessageEvent;
        for (const cb of list) {
          cb(event);
        }
      }

      close() {
        this.closed = true;
      }
    }

    it("connects and dispatches message_created and thread_updated events", () => {
      const events: ThreadEvent[] = [];
      const subscriber = new ThreadEventSubscriber({
        workspaceId: "ws-100",
        eventSourceFactory: (url) => new MockEventSource(url) as unknown as EventSource,
        onEvent: (e) => events.push(e),
      });

      subscriber.connect();
      const mockEs = subscriber.currentSource as unknown as MockEventSource;
      expect(mockEs.url).toContain("workspace_id=ws-100");

      mockEs.emit(
        "message_created",
        JSON.stringify({
          type: "message_created",
          workspace_id: "ws-100",
          thread_id: "th-1",
          content_snippet: "New turn",
        }),
      );

      expect(events).toHaveLength(1);
      expect(events[0].type).toBe("message_created");
      expect(events[0].content_snippet).toBe("New turn");

      subscriber.disconnect();
      expect(mockEs.closed).toBe(true);
    });
  });
});
