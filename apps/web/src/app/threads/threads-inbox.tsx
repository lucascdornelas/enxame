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
  UserIcon,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useI18n } from "@/i18n/context";
import { api, type Channel, type Thread, type ThreadMessage, type ThreadStatus } from "@/lib/api";
import { channelTypeColor, channelTypeLabel } from "@/lib/channels";
import { filterThreads, formatThreadContact, isInternalPilotNote } from "@/lib/threads";
import { cn } from "@/lib/utils";

interface ThreadsInboxProps {
  initialThreads: Thread[];
  channels: Channel[];
}

export function ThreadsInbox({ initialThreads, channels }: ThreadsInboxProps) {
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

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">{t("threads.title")}</h2>
        <p className="mt-0.5 text-sm text-muted-foreground">{t("threads.intro")}</p>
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

                return (
                  <button
                    key={thread.id}
                    type="button"
                    onClick={() => setSelectedThreadId(thread.id)}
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
                  <div className="flex items-center gap-2">
                    <h3 className="font-semibold text-sm text-foreground truncate">
                      {formatThreadContact(selectedThread)}
                    </h3>
                    <Badge
                      variant={selectedThread.status === "open" ? "default" : "outline"}
                      className="text-[0.65rem] py-0"
                    >
                      {selectedThread.status === "open" ? t("threads.statusOpen") : t("threads.statusClosed")}
                    </Badge>
                  </div>
                  <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5">
                    <span className="font-mono text-[0.68rem]">{selectedThread.external_contact_id}</span>
                    {selectedChannel && (
                      <span>· {selectedChannel.name} ({channelTypeLabel(selectedChannel.type)})</span>
                    )}
                  </div>
                </div>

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
                    const isInbound = msg.direction === "inbound";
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
                              : isPilot
                                ? "bg-amber-500/10 border border-amber-500/30 text-foreground rounded-tr-xs"
                                : "bg-primary text-primary-foreground rounded-tr-xs",
                          )}
                        >
                          {/* Sender identification */}
                          <div className="flex items-center gap-1.5 text-[0.68rem] opacity-75 font-medium">
                            {isInbound ? (
                              <>
                                <UserIcon className="size-3" />
                                <span>{formatThreadContact(selectedThread)}</span>
                              </>
                            ) : (
                              <>
                                <BotIcon className="size-3" />
                                <span>Enxame Agent</span>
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
                          <p className="whitespace-pre-wrap">{msg.content}</p>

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
            </>
          )}
        </div>
      </div>
    </div>
  );
}
