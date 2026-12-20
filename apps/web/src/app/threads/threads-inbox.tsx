"use client";

import {
  BotIcon,
  CheckCircle2Icon,
  ExternalLinkIcon,
  FilterIcon,
  Loader2Icon,
  LockIcon,
  MessagesSquareIcon,
  SearchIcon,
  SendIcon,
  SmartphoneIcon,
  UserCheckIcon,
  UserIcon,
  Volume2Icon,
  VolumeXIcon,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { MessageMedia } from "@/components/media/message-media";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useI18n } from "@/i18n/context";
import {
  api,
  type Channel,
  type Thread,
  type ThreadAssignedTo,
  type ThreadMessage,
  type ThreadStatus,
} from "@/lib/api";
import { channelTypeColor, channelTypeLabel } from "@/lib/channels";
import {
  bumpThreadToTop,
  filterThreads,
  formatThreadContact,
  isInternalPilotNote,
  playNotificationSound,
  threadMessageFromEvent,
  useThreadEvents,
} from "@/lib/threads";
import { cn } from "@/lib/utils";

interface ThreadsInboxProps {
  initialThreads: Thread[];
  channels: Channel[];
  workspaceId?: string;
}

export function ThreadsInbox({ initialThreads, channels, workspaceId }: ThreadsInboxProps) {
  const { t } = useI18n();

  const [threads, setThreads] = useState<Thread[]>(initialThreads);
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(
    initialThreads[0]?.id || null,
  );
  const [searchQuery, setSearchQuery] = useState("");
  const [channelFilter, setChannelFilter] = useState("all");

  const [messages, setMessages] = useState<ThreadMessage[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [updatingStatus, setUpdatingStatus] = useState(false);
  const [updatingAssignment, setUpdatingAssignment] = useState(false);
  const [replyText, setReplyText] = useState("");
  const [sendingReply, setSendingReply] = useState(false);
  const [replyError, setReplyError] = useState<string | null>(null);

  const [unreadThreadIds, setUnreadThreadIds] = useState<Set<string>>(new Set());
  const [soundEnabled, setSoundEnabled] = useState<boolean>(() => {
    if (typeof window === "undefined") return true;
    try {
      const saved = localStorage.getItem("enxame_threads_sound");
      return saved !== null ? saved === "true" : true;
    } catch {
      return true;
    }
  });

  function toggleSound() {
    setSoundEnabled((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("enxame_threads_sound", String(next));
      } catch {
        // Ignored
      }
      return next;
    });
  }

  function handleSelectThread(id: string) {
    setSelectedThreadId(id);
    setReplyText("");
    setReplyError(null);
    setUnreadThreadIds((prev) => {
      if (!prev.has(id)) return prev;
      const next = new Set(prev);
      next.delete(id);
      return next;
    });
  }

  // Subscribe to live SSE events on the workspace
  const { connectionStatus } = useThreadEvents(workspaceId, {
    onMessageCreated: (event) => {
      // 1. If message belongs to currently open conversation, append immediately
      if (event.thread_id === selectedThreadId) {
        const newMsg = threadMessageFromEvent(event);
        setMessages((prev) => {
          if (prev.some((m) => m.id === newMsg.id)) return prev;
          return [...prev, newMsg];
        });
      } else {
        // Mark thread as having unread message
        setUnreadThreadIds((prev) => new Set(prev).add(event.thread_id));
      }

      // 2. Play subtle notification sound if inbound turn
      if (soundEnabled && event.direction !== "outbound") {
        playNotificationSound();
      }

      // 3. Reorder conversations: reposition active thread at the top
      setThreads((prev) =>
        bumpThreadToTop(prev, event.thread_id, {
          workspace_id: event.workspace_id,
          channel_id: event.channel_id,
          external_contact_id: event.external_contact_id,
          last_message_at: event.created_at || new Date().toISOString(),
          status: (event.status as ThreadStatus) || undefined,
          assigned_to: (event.assigned_to as ThreadAssignedTo) || undefined,
        }),
      );
    },
    onThreadUpdated: (event) => {
      setThreads((prev) =>
        bumpThreadToTop(prev, event.thread_id, {
          workspace_id: event.workspace_id,
          channel_id: event.channel_id,
          external_contact_id: event.external_contact_id,
          last_message_at: event.created_at || new Date().toISOString(),
          status: (event.status as ThreadStatus) || undefined,
          assigned_to: (event.assigned_to as ThreadAssignedTo) || undefined,
        }),
      );
    },
  });

  // Load messages when selected thread changes
  useEffect(() => {
    if (!selectedThreadId) return;

    let active = true;
    Promise.resolve().then(() => {
      if (active) setLoadingMessages(true);
    });

    api
      .listThreadMessages(selectedThreadId, 100)
      .then((msgs) => {
        if (active) {
          setMessages(msgs);
          setLoadingMessages(false);
        }
      })
      .catch(() => {
        if (active) {
          setMessages([]);
          setLoadingMessages(false);
        }
      });

    return () => {
      active = false;
    };
  }, [selectedThreadId]);

  const filtered = filterThreads(threads, searchQuery, channelFilter);
  const selectedThread = threads.find((th) => th.id === selectedThreadId) || null;
  const selectedChannel = selectedThread
    ? channels.find((c) => c.id === selectedThread.channel_id)
    : null;

  async function handleToggleStatus() {
    if (!selectedThread) return;
    const nextStatus: ThreadStatus = selectedThread.status === "open" ? "closed" : "open";
    setUpdatingStatus(true);
    try {
      const updated = await api.updateThreadStatus(selectedThread.id, nextStatus);
      setThreads((prev) =>
        prev.map((th) => (th.id === updated.id ? { ...th, status: updated.status } : th)),
      );
    } catch {
      // Ignored
    } finally {
      setUpdatingStatus(false);
    }
  }

  async function handleToggleAssignment() {
    if (!selectedThread) return;
    const nextAssigned: ThreadAssignedTo =
      selectedThread.assigned_to === "human" ? "agent" : "human";
    setUpdatingAssignment(true);
    try {
      const updated = await api.assignThread(selectedThread.id, nextAssigned);
      setThreads((prev) =>
        prev.map((th) =>
          th.id === updated.id ? { ...th, assigned_to: updated.assigned_to } : th,
        ),
      );
    } catch {
      // Ignored
    } finally {
      setUpdatingAssignment(false);
    }
  }

  async function handleSendReply() {
    if (!selectedThread || !replyText.trim() || sendingReply) return;
    const content = replyText.trim();
    setSendingReply(true);
    setReplyError(null);
    try {
      const sentMsg = await api.replyThread(selectedThread.id, content);
      setReplyText("");
      setMessages((prev) => {
        if (prev.some((m) => m.id === sentMsg.id)) return prev;
        return [...prev, sentMsg];
      });
    } catch (err: unknown) {
      setReplyError(err instanceof Error ? err.message : "Failed to send reply");
    } finally {
      setSendingReply(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">{t("threads.title")}</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">{t("threads.intro")}</p>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={toggleSound}
            className="h-8 px-2.5 text-xs gap-1.5"
            title={soundEnabled ? t("threads.soundOn") : t("threads.soundOff")}
          >
            {soundEnabled ? (
              <Volume2Icon className="size-3.5 text-foreground" />
            ) : (
              <VolumeXIcon className="size-3.5 text-muted-foreground" />
            )}
            <span className="hidden sm:inline">
              {soundEnabled ? t("threads.soundOn") : t("threads.soundOff")}
            </span>
          </Button>

          <Badge
            variant="outline"
            className={cn(
              "text-xs py-1 px-2 gap-1.5 font-normal",
              connectionStatus === "connected"
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                : "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-400",
            )}
          >
            <span
              className={cn(
                "size-2 rounded-full",
                connectionStatus === "connected"
                  ? "bg-emerald-500 animate-pulse"
                  : "bg-amber-500 animate-ping",
              )}
            />
            <span>
              {connectionStatus === "connected"
                ? t("threads.liveConnected")
                : t("threads.liveConnecting")}
            </span>
          </Badge>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-12 gap-4 h-[75vh] min-h-[500px]">
        {/* Left Column: Conversations list */}
        <div className="md:col-span-4 lg:col-span-5 flex flex-col rounded-xl border border-border/70 bg-card overflow-hidden">
          {/* Filters and search */}
          <div className="p-3 border-b border-border/60 space-y-2.5 bg-muted/20">
            <div className="relative">
              <SearchIcon className="absolute left-2.5 top-2.5 size-3.5 text-muted-foreground" />
              <Input
                placeholder={t("threads.search")}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="pl-8 text-xs h-8"
              />
            </div>

            <div className="flex items-center gap-1.5">
              <FilterIcon className="size-3 text-muted-foreground shrink-0" />
              <Select value={channelFilter} onValueChange={setChannelFilter}>
                <SelectTrigger className="w-full text-xs h-8">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">{t("threads.allChannels")}</SelectItem>
                  {channels.map((ch) => (
                    <SelectItem key={ch.id} value={ch.id}>
                      {ch.name} ({channelTypeLabel(ch.type)})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          {/* List of threads */}
          <div className="flex-1 overflow-y-auto divide-y divide-border/50">
            {filtered.length === 0 ? (
              <div className="p-8 text-center text-xs text-muted-foreground">
                <MessagesSquareIcon className="size-8 mx-auto mb-2 text-muted-foreground/50" />
                <p>{t("threads.empty")}</p>
              </div>
            ) : (
              filtered.map((thread) => {
                const isSelected = thread.id === selectedThreadId;
                const channel = channels.find((c) => c.id === thread.channel_id);
                const contactName = formatThreadContact(thread);
                const hasUnread = unreadThreadIds.has(thread.id);

                return (
                  <button
                    key={thread.id}
                    type="button"
                    onClick={() => handleSelectThread(thread.id)}
                    className={cn(
                      "w-full p-3.5 text-left transition-colors flex items-start justify-between gap-2.5",
                      isSelected
                        ? "bg-primary/10 border-l-2 border-primary"
                        : "hover:bg-muted/50",
                    )}
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-1.5">
                        <span className="font-semibold text-xs text-foreground truncate">
                          {contactName}
                        </span>
                        {hasUnread && (
                          <Badge
                            variant="default"
                            className="text-[0.6rem] py-0 px-1.5 bg-emerald-600 hover:bg-emerald-600 text-white shrink-0 animate-pulse"
                          >
                            {t("threads.newMessageBadge")}
                          </Badge>
                        )}
                        {thread.assigned_to === "human" && (
                          <Badge
                            variant="outline"
                            className="text-[0.6rem] py-0 px-1.5 border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 gap-1 font-normal shrink-0"
                          >
                            <UserCheckIcon className="size-2.5" />
                            <span>{t("threads.assignedHuman")}</span>
                          </Badge>
                        )}
                        {channel && (
                          <Badge
                            variant="outline"
                            className={cn("text-[0.62rem] py-0 px-1.5", channelTypeColor(channel.type))}
                          >
                            {channelTypeLabel(channel.type)}
                          </Badge>
                        )}
                      </div>
                      <p className="font-mono text-[0.68rem] text-muted-foreground truncate">
                        {thread.external_contact_id}
                      </p>
                    </div>

                    <Badge
                      variant={thread.status === "open" ? "default" : "outline"}
                      className="text-[0.62rem] py-0 px-1.5 shrink-0"
                    >
                      {thread.status === "open" ? t("threads.statusOpen") : t("threads.statusClosed")}
                    </Badge>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Right Column: Chat messages viewer */}
        <div className="md:col-span-8 lg:col-span-7 flex flex-col rounded-xl border border-border/70 bg-card overflow-hidden">
          {!selectedThread ? (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-center text-muted-foreground">
              <MessagesSquareIcon className="size-10 text-muted-foreground/40 mb-3" />
              <p className="text-sm">{t("threads.selectHint")}</p>
            </div>
          ) : (
            <>
              {/* Chat header */}
              <div className="p-3.5 border-b border-border/60 bg-muted/20 flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="font-semibold text-sm text-foreground truncate">
                      {formatThreadContact(selectedThread)}
                    </h3>
                    <Badge
                      variant={selectedThread.status === "open" ? "default" : "outline"}
                      className="text-[0.65rem] py-0"
                    >
                      {selectedThread.status === "open" ? t("threads.statusOpen") : t("threads.statusClosed")}
                    </Badge>
                    {selectedThread.assigned_to === "human" ? (
                      <Badge
                        variant="outline"
                        className="border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 gap-1 text-[0.65rem] py-0 font-medium"
                      >
                        <UserCheckIcon className="size-3" />
                        <span>{t("threads.assignedHuman")}</span>
                      </Badge>
                    ) : (
                      <Badge
                        variant="outline"
                        className="border-blue-500/40 bg-blue-500/10 text-blue-600 dark:text-blue-400 gap-1 text-[0.65rem] py-0 font-medium"
                      >
                        <BotIcon className="size-3" />
                        <span>{t("threads.assignedAgent")}</span>
                      </Badge>
                    )}
                  </div>
                  <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5">
                    <span className="font-mono text-[0.68rem]">{selectedThread.external_contact_id}</span>
                    {selectedChannel && (
                      <span>· {selectedChannel.name} ({channelTypeLabel(selectedChannel.type)})</span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  {/* Shortcut to Channel Simulator */}
                  <Button
                    variant="outline"
                    size="sm"
                    asChild
                    className="text-xs h-7 gap-1.5"
                    title={t("threads.testInSimulator")}
                  >
                    <Link
                      href={`/channels/simulator?channelId=${selectedThread.channel_id}&contactId=${encodeURIComponent(
                        selectedThread.external_contact_id,
                      )}`}
                    >
                      <SmartphoneIcon className="size-3" />
                      <span className="hidden sm:inline">{t("threads.testInSimulator")}</span>
                    </Link>
                  </Button>

                  {/* Takeover / Return to Agent Action */}
                  <Button
                    variant={selectedThread.assigned_to === "human" ? "secondary" : "default"}
                    size="sm"
                    disabled={updatingAssignment}
                    onClick={handleToggleAssignment}
                    className="text-xs h-7 gap-1.5"
                  >
                    {updatingAssignment ? (
                      <Loader2Icon className="size-3 animate-spin" />
                    ) : selectedThread.assigned_to === "human" ? (
                      <BotIcon className="size-3" />
                    ) : (
                      <UserCheckIcon className="size-3" />
                    )}
                    <span>
                      {selectedThread.assigned_to === "human"
                        ? t("threads.returnToAgentAction")
                        : t("threads.takeoverAction")}
                    </span>
                  </Button>

                  <Button
                    variant="outline"
                    size="sm"
                    disabled={updatingStatus}
                    onClick={handleToggleStatus}
                    className="text-xs h-7 gap-1.5"
                  >
                    {updatingStatus ? (
                      <Loader2Icon className="size-3 animate-spin" />
                    ) : (
                      <CheckCircle2Icon className="size-3" />
                    )}
                    {selectedThread.status === "open"
                      ? t("threads.closeAction")
                      : t("threads.reopenAction")}
                  </Button>
                </div>
              </div>

              {/* Chat timeline */}
              <div className="flex-1 overflow-y-auto p-4 space-y-4 bg-muted/5">
                {loadingMessages ? (
                  <div className="flex justify-center py-12">
                    <Loader2Icon className="size-6 animate-spin text-muted-foreground" />
                  </div>
                ) : messages.length === 0 ? (
                  <div className="text-center py-12 text-xs text-muted-foreground">
                    {t("threads.noMessages")}
                  </div>
                ) : (
                  messages.map((msg) => {
                    // System timeline marker for handoff transitions
                    if (msg.role === "system") {
                      const isHumanAssigned =
                        msg.content.includes("human") || msg.content.includes("assigned_to_human");
                      return (
                        <div key={msg.id} className="flex justify-center my-2">
                          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-muted/90 border border-border text-[0.7rem] text-muted-foreground shadow-2xs">
                            {isHumanAssigned ? (
                              <UserCheckIcon className="size-3 text-emerald-600 dark:text-emerald-400" />
                            ) : (
                              <BotIcon className="size-3 text-blue-600 dark:text-blue-400" />
                            )}
                            <span>
                              {isHumanAssigned
                                ? t("threads.timelineAssignedToHuman")
                                : t("threads.timelineReturnedToAgent")}
                            </span>
                            <span className="opacity-60 text-[0.62rem]">
                              · {new Date(msg.created_at).toLocaleTimeString([], {
                                hour: "2-digit",
                                minute: "2-digit",
                              })}
                            </span>
                          </div>
                        </div>
                      );
                    }

                    const isInbound = msg.direction === "inbound";
                    const isOperator = msg.role === "operator";
                    const isPilot = isInternalPilotNote(selectedChannel?.mode, msg.direction);

                    return (
                      <div
                        key={msg.id}
                        className={cn(
                          "flex flex-col",
                          isInbound ? "items-start" : "items-end",
                        )}
                      >
                        <div
                          className={cn(
                            "max-w-[85%] rounded-2xl p-3.5 space-y-2 shadow-xs text-sm leading-relaxed",
                            isInbound
                              ? "bg-muted text-foreground rounded-tl-xs"
                              : isOperator
                                ? "bg-emerald-600 dark:bg-emerald-700 text-white rounded-tr-xs"
                                : isPilot
                                  ? "bg-amber-500/10 border border-amber-500/30 text-foreground rounded-tr-xs"
                                  : "bg-primary text-primary-foreground rounded-tr-xs",
                          )}
                        >
                          {/* Sender identification */}
                          <div className="flex items-center gap-1.5 text-[0.68rem] opacity-85 font-medium">
                            {isInbound ? (
                              <>
                                <UserIcon className="size-3" />
                                <span>{formatThreadContact(selectedThread)}</span>
                              </>
                            ) : isOperator ? (
                              <>
                                <UserCheckIcon className="size-3" />
                                <span>{t("threads.operatorAuthor")}</span>
                              </>
                            ) : (
                              <>
                                <BotIcon className="size-3" />
                                <span>{t("threads.agentAuthor")}</span>
                              </>
                            )}
                          </div>

                          {/* Notice banner for Pilot mode */}
                          {isPilot && (
                            <div className="flex items-center gap-1.5 rounded bg-amber-500/15 px-2 py-1 text-[0.68rem] font-semibold text-amber-800 dark:text-amber-200">
                              <LockIcon className="size-3 shrink-0" />
                              <span>{t("threads.pilotNoteNotice")}</span>
                            </div>
                          )}

                          {/* Message body */}
                          {msg.content && <p className="whitespace-pre-wrap">{msg.content}</p>}

                          {/* Media attachments */}
                          {msg.media_urls && msg.media_urls.length > 0 && (
                            <MessageMedia
                              mediaUrls={msg.media_urls}
                              variant={isOperator ? "outbound" : isPilot ? "pilot" : isInbound ? "inbound" : "outbound"}
                            />
                          )}

                          {/* Footer with run link if available */}
                          {msg.run_id && (
                            <div className="pt-1 border-t border-current/15 flex items-center justify-between gap-2 text-[0.68rem]">
                              <Link
                                href={`/runs/${msg.run_id}`}
                                className={cn(
                                  "inline-flex items-center gap-1 font-mono hover:underline",
                                  isInbound || isPilot ? "text-primary" : "text-primary-foreground/90",
                                )}
                              >
                                <ExternalLinkIcon className="size-2.5" />
                                <span>{t("threads.viewRun")} ({msg.run_id.slice(0, 8)})</span>
                              </Link>
                            </div>
                          )}
                        </div>

                        {/* Timestamp */}
                        <span className="text-[0.65rem] font-mono text-muted-foreground px-1 mt-1">
                          {new Date(msg.created_at).toLocaleTimeString([], {
                            hour: "2-digit",
                            minute: "2-digit",
                          })}
                        </span>
                      </div>
                    );
                  })
                )}
              </div>

              {/* Chat Footer: Human Reply Input or Autonomous Agent Notice */}
              {selectedThread.assigned_to === "human" ? (
                <div className="p-3 border-t border-border/60 bg-card space-y-2">
                  {replyError && (
                    <p className="text-xs text-destructive">{replyError}</p>
                  )}
                  <div className="flex items-end gap-2">
                    <textarea
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          handleSendReply();
                        }
                      }}
                      placeholder={t("threads.replyPlaceholder")}
                      disabled={sendingReply}
                      rows={2}
                      className="flex-1 min-h-[44px] max-h-32 resize-y rounded-md border border-input bg-background px-3 py-2 text-xs ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
                    />
                    <Button
                      type="button"
                      size="sm"
                      disabled={sendingReply || !replyText.trim()}
                      onClick={handleSendReply}
                      className="h-10 px-3.5 gap-1.5 text-xs bg-emerald-600 hover:bg-emerald-700 text-white"
                    >
                      {sendingReply ? (
                        <Loader2Icon className="size-3.5 animate-spin" />
                      ) : (
                        <SendIcon className="size-3.5" />
                      )}
                      <span>{sendingReply ? t("threads.sendingReply") : t("threads.sendReply")}</span>
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="p-3 border-t border-border/60 bg-muted/20 flex flex-wrap items-center justify-between gap-3 text-xs">
                  <div className="flex items-center gap-2 text-muted-foreground min-w-0">
                    <BotIcon className="size-4 text-blue-500 shrink-0" />
                    <div className="truncate">
                      <span className="font-medium text-foreground">{t("threads.agentActiveNotice")} </span>
                      <span className="text-muted-foreground hidden sm:inline">
                        {t("threads.takeoverToReplyHint")}
                      </span>
                    </div>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={updatingAssignment}
                    onClick={handleToggleAssignment}
                    className="text-xs h-7 gap-1.5 shrink-0"
                  >
                    {updatingAssignment ? (
                      <Loader2Icon className="size-3 animate-spin" />
                    ) : (
                      <UserCheckIcon className="size-3" />
                    )}
                    <span>{t("threads.takeoverAction")}</span>
                  </Button>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
