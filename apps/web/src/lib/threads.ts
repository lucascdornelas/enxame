import { useEffect, useRef, useState } from "react";

import type {
  ChannelMode,
  MessageDirection,
  MessageRole,
  Thread,
  ThreadAssignedTo,
  ThreadMessage,
  ThreadStatus,
} from "@/lib/api";

export interface ThreadEvent {
  type: "thread_updated" | "message_created" | string;
  workspace_id: string;
  thread_id: string;
  channel_id?: string;
  message_id?: string;
  direction?: MessageDirection | string;
  role?: MessageRole | string;
  content?: string;
  content_snippet?: string;
  media_urls?: string[];
  status?: ThreadStatus | string;
  assigned_to?: ThreadAssignedTo | string;
  external_contact_id?: string;
  created_at?: string;
  metadata?: Record<string, unknown>;
}

export function calculateBackoffDelay(
  attempt: number,
  baseMs = 1000,
  maxMs = 30000,
): number {
  return Math.min(baseMs * Math.pow(2, attempt), maxMs);
}

export function parseThreadEvent(raw: string): ThreadEvent | null {
  if (!raw || typeof raw !== "string") return null;
  try {
    const parsed = JSON.parse(raw);
    if (
      parsed &&
      typeof parsed === "object" &&
      typeof parsed.type === "string" &&
      typeof parsed.thread_id === "string"
    ) {
      return parsed as ThreadEvent;
    }
    return null;
  } catch {
    return null;
  }
}

export function threadMessageFromEvent(event: ThreadEvent): ThreadMessage {
  const direction: MessageDirection =
    event.direction === "outbound" ? "outbound" : "inbound";
  const role: MessageRole =
    (event.role as MessageRole) || (direction === "outbound" ? "assistant" : "user");

  return {
    id: event.message_id || `msg-${Date.now()}`,
    thread_id: event.thread_id,
    workspace_id: event.workspace_id,
    channel_id: event.channel_id || "",
    direction,
    external_message_id: event.message_id || "",
    role,
    content: event.content || event.content_snippet || "",
    media_urls: event.media_urls || [],
    run_id: (event.metadata?.run_id as string) || null,
    created_at: event.created_at || new Date().toISOString(),
  };
}

export function bumpThreadToTop(
  threads: Thread[],
  threadId: string,
  updates?: Partial<Thread>,
): Thread[] {
  const index = threads.findIndex((t) => t.id === threadId);
  if (index === -1) {
    const newThread: Thread = {
      id: threadId,
      workspace_id: updates?.workspace_id || "",
      channel_id: updates?.channel_id || "",
      external_contact_id: updates?.external_contact_id || threadId,
      contact_metadata: updates?.contact_metadata || {},
      status: (updates?.status as ThreadStatus) || "open",
      assigned_to: (updates?.assigned_to as ThreadAssignedTo) || "agent",
      last_message_at: updates?.last_message_at || new Date().toISOString(),
      created_at: updates?.created_at || new Date().toISOString(),
      updated_at: updates?.updated_at || new Date().toISOString(),
      ...(updates || {}),
    };
    return [newThread, ...threads];
  }
  const current = threads[index];
  const cleanUpdates: Partial<Thread> = {};
  if (updates) {
    for (const [key, val] of Object.entries(updates)) {
      if (val !== undefined) {
        (cleanUpdates as Record<string, unknown>)[key] = val;
      }
    }
  }
  const updated: Thread = { ...current, ...cleanUpdates };
  return [updated, ...threads.slice(0, index), ...threads.slice(index + 1)];
}

/**
 * Plays a subtle, pleasant two-tone audio chime using the Web Audio API.
 * Synthesized directly without requiring external mp3/wav files.
 */
export function playNotificationSound(): void {
  if (typeof window === "undefined") return;
  try {
    const audioCtx = new (window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext)();
    if (!audioCtx) return;

    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();

    osc.type = "sine";
    osc.frequency.setValueAtTime(587.33, audioCtx.currentTime); // D5
    osc.frequency.exponentialRampToValueAtTime(880, audioCtx.currentTime + 0.1); // A5

    gain.gain.setValueAtTime(0.04, audioCtx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.25);

    osc.connect(gain);
    gain.connect(audioCtx.destination);

    osc.start();
    osc.stop(audioCtx.currentTime + 0.25);
  } catch {
    // Silently ignore if blocked by browser autoplay policy
  }
}

export interface ThreadEventSubscriberOptions {
  workspaceId?: string;
  baseUrl?: string;
  eventSourceFactory?: (url: string) => EventSource;
  onEvent?: (event: ThreadEvent) => void;
  onMessageCreated?: (event: ThreadEvent) => void;
  onThreadUpdated?: (event: ThreadEvent) => void;
  onStatusChange?: (status: "connected" | "connecting" | "reconnecting" | "disconnected") => void;
}

export class ThreadEventSubscriber {
  private options: ThreadEventSubscriberOptions;
  private source: EventSource | null = null;
  private attempt = 0;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private closed = false;

  constructor(options: ThreadEventSubscriberOptions) {
    this.options = options;
  }

  get currentSource(): EventSource | null {
    return this.source;
  }

  connect() {
    this.closed = false;
    this.clearRetryTimer();
    this.closeSource();

    const baseUrl = this.options.baseUrl || "/api/threads/stream";
    const url = this.options.workspaceId
      ? `${baseUrl}?workspace_id=${encodeURIComponent(this.options.workspaceId)}`
      : baseUrl;

    this.options.onStatusChange?.(this.attempt === 0 ? "connecting" : "reconnecting");

    const factory = this.options.eventSourceFactory || ((u: string) => new EventSource(u));
    try {
      this.source = factory(url);
    } catch {
      this.scheduleReconnect();
      return;
    }

    this.source.onopen = () => {
      this.attempt = 0;
      this.options.onStatusChange?.("connected");
    };

    const handleMessage = (type: string, dataStr: string) => {
      const event = parseThreadEvent(dataStr);
      if (!event) return;
      this.options.onEvent?.(event);
      if (type === "message_created" || event.type === "message_created") {
        this.options.onMessageCreated?.(event);
      } else if (type === "thread_updated" || event.type === "thread_updated") {
        this.options.onThreadUpdated?.(event);
      }
    };

    this.source.addEventListener("message_created", (ev: Event) => {
      handleMessage("message_created", (ev as MessageEvent).data);
    });

    this.source.addEventListener("thread_updated", (ev: Event) => {
      handleMessage("thread_updated", (ev as MessageEvent).data);
    });

    this.source.onmessage = (ev: MessageEvent) => {
      handleMessage("message", ev.data);
    };

    this.source.onerror = () => {
      if (this.closed) return;
      this.closeSource();
      this.scheduleReconnect();
    };
  }

  private scheduleReconnect() {
    if (this.closed) return;
    const delay = calculateBackoffDelay(this.attempt);
    this.attempt++;
    this.options.onStatusChange?.("reconnecting");
    this.retryTimer = setTimeout(() => {
      if (!this.closed) {
        this.connect();
      }
    }, delay);
  }

  private closeSource() {
    if (this.source) {
      try {
        this.source.close();
      } catch {
        // Ignored
      }
      this.source = null;
    }
  }

  private clearRetryTimer() {
    if (this.retryTimer) {
      clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
  }

  disconnect() {
    this.closed = true;
    this.clearRetryTimer();
    this.closeSource();
    this.options.onStatusChange?.("disconnected");
  }
}

export function useThreadEvents(
  workspaceId?: string,
  options?: Omit<ThreadEventSubscriberOptions, "workspaceId"> & { enabled?: boolean },
) {
  const [connectionStatus, setConnectionStatus] = useState<
    "connected" | "connecting" | "reconnecting" | "disconnected"
  >("disconnected");

  const optionsRef = useRef(options);
  useEffect(() => {
    optionsRef.current = options;
  }, [options]);

  useEffect(() => {
    if (options?.enabled === false) return;

    const subscriber = new ThreadEventSubscriber({
      workspaceId,
      ...optionsRef.current,
      onEvent: (event) => optionsRef.current?.onEvent?.(event),
      onMessageCreated: (event) => optionsRef.current?.onMessageCreated?.(event),
      onThreadUpdated: (event) => optionsRef.current?.onThreadUpdated?.(event),
      onStatusChange: (status) => {
        setConnectionStatus(status);
        optionsRef.current?.onStatusChange?.(status);
      },
    });

    subscriber.connect();

    return () => {
      subscriber.disconnect();
    };
  }, [workspaceId, options?.enabled]);

  return { connectionStatus };
}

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
