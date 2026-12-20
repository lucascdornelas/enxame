"use client";

import {
  ArrowLeftIcon,
  BotIcon,
  CheckCheckIcon,
  CopyIcon,
  ExternalLinkIcon,
  ImageIcon,
  Loader2Icon,
  MicIcon,
  RefreshCwIcon,
  SendIcon,
  SmartphoneIcon,
  SquareIcon,
  TerminalIcon,
  Trash2Icon,
  UserCheckIcon,
  WifiIcon,
  XIcon,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
  type ThreadMessage,
} from "@/lib/api";
import { channelTypeColor, channelTypeLabel } from "@/lib/channels";
import {
  threadMessageFromEvent,
  useThreadEvents,
} from "@/lib/threads";
import { cn } from "@/lib/utils";

interface ChannelSimulatorProps {
  channels: Channel[];
  initialChannelId?: string;
  initialContactId?: string;
  initialAgentId?: string;
  workspaceId?: string;
}

export function ChannelSimulator({
  channels,
  initialChannelId,
  initialContactId,
  initialAgentId,
  workspaceId,
}: ChannelSimulatorProps) {
  const { t } = useI18n();

  // Pick initial channel: either matching initialChannelId, or channel matching initialAgentId, or first sandbox, or first available
  const activeChannels = channels.filter((c) => c.status === "active");
  const defaultChannel =
    activeChannels.find((c) => c.id === initialChannelId) ||
    activeChannels.find((c) => initialAgentId && c.agent_id === initialAgentId) ||
    activeChannels.find((c) => c.is_sandbox) ||
    activeChannels[0] ||
    null;

  const [selectedChannelId, setSelectedChannelId] = useState<string>(
    defaultChannel?.id || "",
  );
  const [contactId, setContactId] = useState<string>(
    initialContactId || "+5511999999999",
  );
  const [contactName, setContactName] = useState<string>("");

  const [activeThread, setActiveThread] = useState<Thread | null>(null);
  const activeThreadIdRef = useRef<string | null>(null);
  const [messages, setMessages] = useState<ThreadMessage[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);

  const [inputText, setInputText] = useState("");
  const [pendingMediaUrls, setPendingMediaUrls] = useState<string[]>([]);
  const [sending, setSending] = useState(false);
  const [isTyping, setIsTyping] = useState(false);

  // Audio recording state
  const [isRecording, setIsRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const recordingTimerRef = useRef<NodeJS.Timeout | null>(null);

  // File input ref for images
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const chatBottomRef = useRef<HTMLDivElement | null>(null);

  const [copiedTunnel, setCopiedTunnel] = useState(false);

  const selectedChannel = channels.find((c) => c.id === selectedChannelId) || null;

  // Auto-scroll chat to bottom
  useEffect(() => {
    chatBottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isTyping, pendingMediaUrls]);

  // Keep activeThreadIdRef in sync
  useEffect(() => {
    activeThreadIdRef.current = activeThread?.id || null;
  }, [activeThread]);

  // Load existing thread and messages when channel or contactId changes
  useEffect(() => {
    let active = true;

    function resetConversationState() {
      if (active) {
        setActiveThread(null);
        activeThreadIdRef.current = null;
        setMessages([]);
        setLoadingHistory(false);
      }
    }

    if (!selectedChannelId || !contactId.trim()) {
      Promise.resolve().then(resetConversationState);
      return () => {
        active = false;
      };
    }

    Promise.resolve().then(() => {
      if (active) setLoadingHistory(true);
    });

    api
      .listThreads({ channel_id: selectedChannelId })
      .then(async (threads) => {
        if (!active) return;
        const matching = threads.find((th) => th.external_contact_id === contactId.trim());
        if (matching) {
          setActiveThread(matching);
          activeThreadIdRef.current = matching.id;
          const msgs = await api.listThreadMessages(matching.id, 50).catch(() => []);
          if (active) {
            setMessages(msgs);
            setLoadingHistory(false);
          }
        } else {
          resetConversationState();
        }
      })
      .catch(() => {
        resetConversationState();
      });

    return () => {
      active = false;
    };
  }, [selectedChannelId, contactId]);

  // Real-time updates via SSE
  useThreadEvents(workspaceId, {
    onMessageCreated: (event) => {
      // Must match current channel if channel_id is present
      if (event.channel_id && selectedChannelId && event.channel_id !== selectedChannelId) {
        return;
      }

      const matchesContact =
        event.external_contact_id === contactId ||
        (activeThread && event.thread_id === activeThread.id) ||
        (activeThreadIdRef.current && event.thread_id === activeThreadIdRef.current);

      if (matchesContact) {
        const newMsg = threadMessageFromEvent(event);
        setMessages((prev) => {
          // If this is an inbound turn, replace any optimistic temp message with identical text
          if (newMsg.direction === "inbound") {
            const tempIndex = prev.findIndex(
              (m) => m.id.startsWith("temp-") && m.content === newMsg.content,
            );
            if (tempIndex !== -1) {
              const updated = [...prev];
              updated[tempIndex] = newMsg;
              return updated;
            }
          }
          if (prev.some((m) => m.id === newMsg.id)) return prev;
          return [...prev, newMsg];
        });

        // If outbound response arrived, stop typing indicator
        if (event.direction === "outbound") {
          setIsTyping(false);
        }
      }
    },
    onThreadUpdated: (event) => {
      if (
        (activeThread && event.thread_id === activeThread.id) ||
        (activeThreadIdRef.current && event.thread_id === activeThreadIdRef.current) ||
        (event.channel_id === selectedChannelId && event.external_contact_id === contactId)
      ) {
        setActiveThread((prev) =>
          prev
            ? {
                ...prev,
                status: (event.status as Thread["status"]) || prev.status,
                assigned_to: (event.assigned_to as Thread["assigned_to"]) || prev.assigned_to,
              }
            : null,
        );
      }
    },
  });

  // Start a fresh conversation with a randomized contact number
  function handleNewConversation() {
    const randomSuffix = Math.floor(10000000 + Math.random() * 90000000);
    const newNumber = `+55119${randomSuffix}`;
    setContactId(newNumber);
    setMessages([]);
    setActiveThread(null);
    setPendingMediaUrls([]);
    setInputText("");
    setIsTyping(false);
  }

  // Handle image file attachment
  function handlePickImage(e: React.ChangeEvent<HTMLInputElement>) {
    const files = e.target.files;
    if (!files || files.length === 0) return;
    const file = files[0];
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setPendingMediaUrls((prev) => [...prev, reader.result as string]);
      }
    };
    reader.readAsDataURL(file);
    e.target.value = "";
  }

  function handleRemoveMedia(index: number) {
    setPendingMediaUrls((prev) => prev.filter((_, i) => i !== index));
  }

  // Handle voice recording start
  async function handleStartRecording() {
    if (typeof window === "undefined" || !navigator?.mediaDevices?.getUserMedia) {
      alert(t("simulator.micError"));
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioChunksRef.current = [];
      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          audioChunksRef.current.push(event.data);
        }
      };

      recorder.onstop = () => {
        const audioBlob = new Blob(audioChunksRef.current, { type: "audio/webm" });
        const reader = new FileReader();
        reader.onloadend = () => {
          if (typeof reader.result === "string") {
            // Automatically dispatch the audio as a voice message
            handleSendSimulatedTurn("", [reader.result]);
          }
        };
        reader.readAsDataURL(audioBlob);

        // Stop all media tracks to release microphone
        stream.getTracks().forEach((track) => track.stop());
      };

      recorder.start();
      setIsRecording(true);
      setRecordingSeconds(0);

      recordingTimerRef.current = setInterval(() => {
        setRecordingSeconds((prev) => prev + 1);
      }, 1000);
    } catch {
      alert(t("simulator.micError"));
    }
  }

  // Stop recording and send audio
  function handleStopRecordingAndSend() {
    if (recordingTimerRef.current) {
      clearInterval(recordingTimerRef.current);
      recordingTimerRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.stop();
    }
    setIsRecording(false);
  }

  // Cancel recording without sending
  function handleCancelRecording() {
    if (recordingTimerRef.current) {
      clearInterval(recordingTimerRef.current);
      recordingTimerRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.ondataavailable = null;
      mediaRecorderRef.current.onstop = null;
      mediaRecorderRef.current.stop();
      mediaRecorderRef.current.stream.getTracks().forEach((track) => track.stop());
    }
    setIsRecording(false);
    setRecordingSeconds(0);
  }

  // Send simulated turn
  async function handleSendSimulatedTurn(textToSend = inputText, mediaToSend = pendingMediaUrls) {
    if (!selectedChannelId) return;
    const content = textToSend.trim();
    if (!content && mediaToSend.length === 0) return;

    setSending(true);
    setInputText("");
    setPendingMediaUrls([]);

    // Optimistically show message in UI
    const tempInboundMsg: ThreadMessage = {
      id: `temp-${Date.now()}`,
      thread_id: activeThread?.id || `sim-thread-${Date.now()}`,
      workspace_id: workspaceId || "",
      channel_id: selectedChannelId,
      direction: "inbound",
      external_message_id: `temp-ext-${Date.now()}`,
      role: "user",
      content,
      media_urls: mediaToSend,
      run_id: null,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, tempInboundMsg]);

    // If channel is in autonomous mode and not assigned to human, indicate typing
    if (activeThread?.assigned_to !== "human") {
      setIsTyping(true);
    }

    try {
      const res = await api.simulateChannelMessage(selectedChannelId, {
        external_contact_id: contactId.trim(),
        content,
        media_urls: mediaToSend,
        contact_metadata: { name: (contactName.trim() || t("simulator.defaultContactName")) },
      });

      if (res.thread_id) {
        activeThreadIdRef.current = res.thread_id;
      }

      if (res.thread_id && (!activeThread || activeThread.id !== res.thread_id)) {
        setActiveThread((prev) =>
          prev
            ? { ...prev, id: res.thread_id }
            : {
                id: res.thread_id,
                workspace_id: workspaceId || "",
                channel_id: selectedChannelId,
                external_contact_id: contactId.trim(),
                contact_metadata: { name: (contactName.trim() || t("simulator.defaultContactName")) },
                status: "open",
                assigned_to: "agent",
                last_message_at: new Date().toISOString(),
                created_at: new Date().toISOString(),
                updated_at: new Date().toISOString(),
              },
        );
      }
    } catch {
      setIsTyping(false);
    } finally {
      setSending(false);
    }
  }

  function handleCopyTunnelCommand() {
    navigator.clipboard.writeText("cloudflared tunnel --url http://localhost:8000");
    setCopiedTunnel(true);
    setTimeout(() => setCopiedTunnel(false), 2000);
  }

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link
            href="/channels"
            className="inline-flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors mb-1.5"
          >
            <ArrowLeftIcon className="size-3.5" />
            {t("channels.simulatorShortcut")} / {t("nav.channels")}
          </Link>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold tracking-tight">{t("simulator.title")}</h1>
            <Badge variant="outline" className="border-primary/30 bg-primary/10 text-primary text-xs font-normal">
              Interactive Test Client
            </Badge>
          </div>
          <p className="mt-1 text-sm text-muted-foreground max-w-2xl">{t("simulator.intro")}</p>
        </div>

        <div className="flex items-center gap-2">
          {activeThread && (
            <Button variant="outline" size="sm" asChild className="gap-1.5 text-xs h-8">
              <Link href={`/threads`}>
                <ExternalLinkIcon className="size-3.5" />
                <span>{t("simulator.openInInbox")}</span>
              </Link>
            </Button>
          )}

          <Button
            variant="outline"
            size="sm"
            onClick={handleNewConversation}
            className="gap-1.5 text-xs h-8"
          >
            <RefreshCwIcon className="size-3.5" />
            <span>{t("simulator.newConversation")}</span>
          </Button>
        </div>
      </div>

      {/* Main Simulator Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left Column / Control Panel */}
        <div className="lg:col-span-4 space-y-4">
          {/* Target Channel & Contact Settings */}
          <Card className="border-border/70 shadow-xs">
            <CardHeader className="pb-3">
              <CardTitle className="text-sm font-semibold flex items-center gap-2">
                <SmartphoneIcon className="size-4 text-primary" />
                <span>{t("simulator.configTitle")}</span>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3.5 text-xs">
              {/* Channel Selector */}
              <div className="space-y-1.5">
                <label className="font-medium text-foreground">{t("simulator.channel")}</label>
                {activeChannels.length === 0 ? (
                  <div className="rounded-md border border-amber-500/30 bg-amber-500/10 p-2.5 text-amber-700 dark:text-amber-300">
                    <p>{t("simulator.noChannels")}</p>
                    <Link href="/channels" className="underline font-semibold mt-1 inline-block">
                      {t("simulator.createSandboxPrompt")}
                    </Link>
                  </div>
                ) : (
                  <Select value={selectedChannelId} onValueChange={setSelectedChannelId}>
                    <SelectTrigger className="w-full text-xs h-9">
                      <SelectValue placeholder={t("simulator.selectChannel")} />
                    </SelectTrigger>
                    <SelectContent>
                      {activeChannels.map((ch) => (
                        <SelectItem key={ch.id} value={ch.id}>
                          <div className="flex items-center gap-2">
                            <span>{ch.name}</span>
                            <span className="text-[0.65rem] text-muted-foreground">
                              ({channelTypeLabel(ch.type)})
                            </span>
                            {ch.is_sandbox && (
                              <Badge variant="outline" className="text-[0.6rem] py-0 px-1 border-amber-500/40 text-amber-600 dark:text-amber-400">
                                Sandbox
                              </Badge>
                            )}
                          </div>
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </div>

              {/* Contact Identifier */}
              <div className="space-y-1.5">
                <label className="font-medium text-foreground">{t("simulator.contactId")}</label>
                <Input
                  value={contactId}
                  onChange={(e) => setContactId(e.target.value)}
                  placeholder="+5511999999999"
                  className="font-mono text-xs h-8"
                />
              </div>

              {/* Contact Name */}
              <div className="space-y-1.5">
                <label className="font-medium text-foreground">{t("simulator.contactName")}</label>
                <Input
                  value={contactName}
                  onChange={(e) => setContactName(e.target.value)}
                  placeholder={t("simulator.defaultContactName")}
                  className="text-xs h-8"
                />
              </div>

              {/* Active Thread Status Badge */}
              <div className="pt-2 border-t border-border/60 flex items-center justify-between text-muted-foreground">
                <span>{t("simulator.currentOwnership")}</span>
                {activeThread?.assigned_to === "human" ? (
                  <Badge variant="outline" className="border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 gap-1 text-[0.68rem] py-0.5">
                    <UserCheckIcon className="size-3" />
                    <span>{t("threads.assignedHuman")}</span>
                  </Badge>
                ) : (
                  <Badge variant="outline" className="border-blue-500/40 bg-blue-500/10 text-blue-600 dark:text-blue-400 gap-1 text-[0.68rem] py-0.5">
                    <BotIcon className="size-3" />
                    <span>{t("threads.assignedAgent")}</span>
                  </Badge>
                )}
              </div>
            </CardContent>
          </Card>

          {/* Testing Guide Card */}
          <Card className="border-border/70 shadow-xs bg-muted/20">
            <CardHeader className="pb-2">
              <CardTitle className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                {t("simulator.guideTitle")}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs leading-relaxed text-foreground/90">
              <p>{t("simulator.guideStep1")}</p>
              <p>{t("simulator.guideStep2")}</p>
              <p>{t("simulator.guideStep3")}</p>
              <p>{t("simulator.guideStep4")}</p>
            </CardContent>
          </Card>

          {/* Staging with Real Telegram Card */}
          <Card className="border-border/70 shadow-xs bg-card">
            <CardHeader className="pb-2">
              <CardTitle className="text-xs font-semibold text-foreground flex items-center gap-1.5">
                <TerminalIcon className="size-3.5 text-primary" />
                <span>{t("simulator.stagingTitle")}</span>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs text-muted-foreground">
              <p>{t("simulator.stagingTelegramHint")}</p>
              <div className="relative group">
                <pre className="rounded bg-muted p-2.5 font-mono text-[0.68rem] text-foreground overflow-x-auto select-all">
                  cloudflared tunnel --url http://localhost:8000
                </pre>
                <Button
                  size="icon-xs"
                  variant="ghost"
                  onClick={handleCopyTunnelCommand}
                  className="absolute right-1.5 top-1.5 text-muted-foreground hover:text-foreground"
                >
                  <CopyIcon className="size-3" />
                </Button>
              </div>
              {copiedTunnel && (
                <span className="text-[0.65rem] text-emerald-600 font-medium">{t("simulator.copied")}</span>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Center / Smartphone Device Mockup */}
        <div className="lg:col-span-8 flex justify-center py-2">
          <div
            data-slot="smartphone-mockup"
            className="w-[360px] sm:w-[390px] h-[700px] rounded-[44px] border-[10px] border-slate-900 dark:border-slate-800 shadow-2xl bg-background flex flex-col overflow-hidden relative ring-1 ring-border/80 select-none"
          >
            {/* Top Speaker & Camera Notch */}
            <div className="absolute top-2.5 left-1/2 -translate-x-1/2 z-30 flex items-center gap-2 px-4 py-0.5 rounded-full bg-slate-900 text-slate-400">
              <div className="size-2 rounded-full bg-slate-800 border border-slate-700" />
              <div className="w-10 h-1.5 rounded-full bg-slate-800" />
            </div>

            {/* Smartphone Status Bar */}
            <div className="pt-3 pb-1 px-6 bg-slate-900 text-white flex items-center justify-between text-[0.68rem] font-medium z-20">
              <span>
                {new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </span>
              <div className="flex items-center gap-1.5">
                <WifiIcon className="size-3" />
                <div className="flex items-center text-[0.62rem] font-mono">
                  <span>98%</span>
                </div>
              </div>
            </div>

            {/* In-Phone Messaging App Header (WhatsApp style) */}
            <div className="px-3.5 py-2.5 bg-emerald-700 dark:bg-emerald-800 text-white flex items-center justify-between shadow-xs z-20">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="size-8 rounded-full bg-emerald-600 border border-white/20 flex items-center justify-center font-bold text-xs uppercase shrink-0">
                  {(contactName || t("simulator.defaultContactName")).charAt(0) || "C"}
                </div>
                <div className="min-w-0">
                  <h3 className="font-semibold text-xs leading-tight truncate">
                    {contactName || t("simulator.defaultContactName")}
                  </h3>
                  <p className="text-[0.65rem] text-emerald-100/90 truncate">
                    {isTyping ? t("simulator.typing") : t("simulator.online")}
                  </p>
                </div>
              </div>

              {selectedChannel && (
                <Badge
                  variant="outline"
                  className={cn(
                    "text-[0.62rem] py-0 px-1.5 border-white/30 text-white bg-white/10 shrink-0",
                    channelTypeColor(selectedChannel.type),
                  )}
                >
                  {selectedChannel.name}
                </Badge>
              )}
            </div>

            {/* Chat Messages Timeline */}
            <div
              className="flex-1 overflow-y-auto p-3.5 space-y-3 bg-muted/15"
              style={{
                backgroundImage:
                  "radial-gradient(circle at 1px 1px, rgba(0, 0, 0, 0.04) 1px, transparent 0)",
                backgroundSize: "16px 16px",
              }}
            >
              {loadingHistory ? (
                <div className="flex justify-center py-12">
                  <Loader2Icon className="size-5 animate-spin text-muted-foreground" />
                </div>
              ) : messages.length === 0 ? (
                <div className="text-center py-20 px-4 text-xs text-muted-foreground space-y-1.5">
                  <SmartphoneIcon className="size-8 mx-auto text-muted-foreground/40" />
                  <p className="font-medium text-foreground">{t("simulator.startPrompt")}</p>
                  <p className="text-[0.7rem]">{t("simulator.startHint")}</p>
                </div>
              ) : (
                messages.map((msg) => {
                  if (msg.role === "system") {
                    const isHumanAssigned =
                      msg.content.includes("human") || msg.content.includes("assigned_to_human");
                    return (
                      <div key={msg.id} className="flex justify-center my-1.5">
                        <div className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-background/90 border border-border text-[0.62rem] text-muted-foreground shadow-2xs">
                          {isHumanAssigned ? (
                            <UserCheckIcon className="size-2.5 text-emerald-600" />
                          ) : (
                            <BotIcon className="size-2.5 text-blue-600" />
                          )}
                          <span>
                            {isHumanAssigned
                              ? t("threads.timelineAssignedToHuman")
                              : t("threads.timelineReturnedToAgent")}
                          </span>
                        </div>
                      </div>
                    );
                  }

                  const isInbound = msg.direction === "inbound";
                  const isOperator = msg.role === "operator";

                  return (
                    <div
                      key={msg.id}
                      className={cn("flex flex-col", isInbound ? "items-end" : "items-start")}
                    >
                      <div
                        className={cn(
                          "max-w-[85%] rounded-2xl p-2.5 space-y-1.5 shadow-2xs text-xs leading-relaxed",
                          isInbound
                            ? "bg-emerald-600 dark:bg-emerald-700 text-white rounded-tr-xs"
                            : isOperator
                              ? "bg-card border-2 border-emerald-500/70 text-foreground rounded-tl-xs"
                              : "bg-card border border-border/80 text-foreground rounded-tl-xs",
                        )}
                      >
                        {/* Author Label on Inbound vs Outbound */}
                        {!isInbound && (
                          <div className="flex items-center gap-1 text-[0.65rem] font-semibold opacity-90 pb-0.5 border-b border-border/50">
                            {isOperator ? (
                              <>
                                <UserCheckIcon className="size-3 text-emerald-600 dark:text-emerald-400" />
                                <span className="text-emerald-600 dark:text-emerald-400">
                                  {t("simulator.operatorAuthor")}
                                </span>
                              </>
                            ) : (
                              <>
                                <BotIcon className="size-3 text-blue-500" />
                                <span className="text-blue-500">
                                  {t("simulator.agentAuthor")}
                                </span>
                              </>
                            )}
                          </div>
                        )}

                        {/* Content text */}
                        {msg.content && <p className="whitespace-pre-wrap">{msg.content}</p>}

                        {/* Attached Media (Audio/Image) */}
                        {msg.media_urls && msg.media_urls.length > 0 && (
                          <MessageMedia
                            mediaUrls={msg.media_urls}
                            variant={isInbound ? "inbound" : "outbound"}
                          />
                        )}

                        {/* Message timestamp and checkmarks */}
                        <div
                          className={cn(
                            "flex items-center justify-end gap-1 text-[0.58rem]",
                            isInbound ? "text-emerald-100/80" : "text-muted-foreground",
                          )}
                        >
                          <span>
                            {new Date(msg.created_at).toLocaleTimeString([], {
                              hour: "2-digit",
                              minute: "2-digit",
                            })}
                          </span>
                          {isInbound && <CheckCheckIcon className="size-3 text-emerald-200" />}
                        </div>
                      </div>
                    </div>
                  );
                })
              )}

              {/* Typing indicator bubble */}
              {isTyping && (
                <div className="flex items-start">
                  <div className="bg-card border border-border/80 rounded-2xl rounded-tl-xs px-3 py-2 text-xs flex items-center gap-1.5 shadow-2xs">
                    <BotIcon className="size-3 text-blue-500 animate-pulse" />
                    <span className="text-[0.68rem] text-muted-foreground">
                      {t("simulator.typing")}
                    </span>
                    <span className="flex gap-0.5">
                      <span className="size-1 rounded-full bg-muted-foreground/60 animate-bounce" />
                      <span
                        className="size-1 rounded-full bg-muted-foreground/60 animate-bounce"
                        style={{ animationDelay: "150ms" }}
                      />
                      <span
                        className="size-1 rounded-full bg-muted-foreground/60 animate-bounce"
                        style={{ animationDelay: "300ms" }}
                      />
                    </span>
                  </div>
                </div>
              )}

              <div ref={chatBottomRef} />
            </div>

            {/* Pending Attachments Bar */}
            {pendingMediaUrls.length > 0 && (
              <div className="p-2 bg-muted/40 border-t border-border/60 flex items-center gap-2 overflow-x-auto">
                {pendingMediaUrls.map((url, i) => (
                  <div key={i} className="relative group shrink-0">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={url}
                      alt="Attachment preview"
                      className="size-12 rounded object-cover border border-border"
                    />
                    <button
                      type="button"
                      onClick={() => handleRemoveMedia(i)}
                      className="absolute -top-1 -right-1 size-4 rounded-full bg-destructive text-white flex items-center justify-center text-[0.6rem] shadow-xs"
                    >
                      <XIcon className="size-2.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            {/* Active Voice Recording Bar */}
            {isRecording ? (
              <div className="p-2.5 bg-destructive/10 border-t border-destructive/20 flex items-center justify-between gap-2 z-20">
                <div className="flex items-center gap-2">
                  <span className="size-2.5 rounded-full bg-destructive animate-ping" />
                  <span className="text-xs font-mono font-medium text-destructive">
                    {Math.floor(recordingSeconds / 60)
                      .toString()
                      .padStart(2, "0")}
                    :{(recordingSeconds % 60).toString().padStart(2, "0")}
                  </span>
                  <span className="text-xs text-destructive font-medium">
                    {t("simulator.recording")}
                  </span>
                </div>

                <div className="flex items-center gap-1.5">
                  <Button
                    size="icon-xs"
                    variant="ghost"
                    onClick={handleCancelRecording}
                    className="text-muted-foreground hover:text-destructive"
                  >
                    <Trash2Icon className="size-3.5" />
                  </Button>
                  <Button
                    size="sm"
                    variant="destructive"
                    onClick={handleStopRecordingAndSend}
                    className="h-7 text-xs px-2.5 gap-1"
                  >
                    <SquareIcon className="size-3 fill-current" />
                    <span>{t("simulator.stopAndSend")}</span>
                  </Button>
                </div>
              </div>
            ) : (
              /* Normal Input Bar */
              <div className="p-2.5 bg-card border-t border-border/60 flex items-center gap-1.5 z-20">
                {/* File picker button for images */}
                <input
                  type="file"
                  accept="image/*"
                  ref={fileInputRef}
                  onChange={handlePickImage}
                  className="hidden"
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  onClick={() => fileInputRef.current?.click()}
                  title={t("simulator.attachImage")}
                  className="text-muted-foreground hover:text-foreground shrink-0"
                >
                  <ImageIcon className="size-4" />
                </Button>

                {/* Text input */}
                <input
                  type="text"
                  value={inputText}
                  onChange={(e) => setInputText(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleSendSimulatedTurn();
                    }
                  }}
                  placeholder={t("simulator.inputPlaceholder")}
                  disabled={sending}
                  className="flex-1 bg-muted/40 rounded-full px-3.5 py-1.5 text-xs focus:outline-none focus:ring-1 focus:ring-primary border border-border/60"
                />

                {/* Voice audio mic button */}
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  onClick={handleStartRecording}
                  title={t("simulator.recording")}
                  className="text-muted-foreground hover:text-foreground shrink-0"
                >
                  <MicIcon className="size-4" />
                </Button>

                {/* Send button */}
                <Button
                  type="button"
                  size="icon-xs"
                  disabled={sending || (!inputText.trim() && pendingMediaUrls.length === 0)}
                  onClick={() => handleSendSimulatedTurn()}
                  className="size-7 rounded-full bg-emerald-600 hover:bg-emerald-700 text-white shrink-0"
                >
                  {sending ? (
                    <Loader2Icon className="size-3.5 animate-spin" />
                  ) : (
                    <SendIcon className="size-3.5" />
                  )}
                </Button>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
