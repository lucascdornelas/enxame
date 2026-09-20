"use client";

import {
  HistoryIcon,
  PlusIcon,
  SendIcon,
  SparklesIcon,
  Trash2Icon,
  XIcon,
} from "lucide-react";
import React, { useEffect, useRef, useState } from "react";

import { ConfirmButton } from "@/components/confirm-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useI18n } from "@/i18n/context";
import type { ArchitectMessage, ArchitectSessionSummary } from "@/lib/api";
import { renderMarkdown } from "@/lib/markdown";

export interface ArchitectChatProps {
  messages: ArchitectMessage[];
  sending: boolean;
  sessions: ArchitectSessionSummary[];
  activeSessionId: string | null;
  onSendMessage: (content: string) => void;
  onSelectSession: (id: string) => void;
  onNewSession: () => void;
  onDeleteSession: (id: string) => void;
}

export function ArchitectChat({
  messages,
  sending,
  sessions,
  activeSessionId,
  onSendMessage,
  onSelectSession,
  onNewSession,
  onDeleteSession,
}: ArchitectChatProps) {
  const { t } = useI18n();
  const [inputValue, setInputValue] = useState("");
  const [showHistory, setShowHistory] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  const handleSend = () => {
    const trimmed = inputValue.trim();
    if (!trimmed || sending) return;
    onSendMessage(trimmed);
    setInputValue("");
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const inspirationChips = [
    { key: "support", text: t("architect.inspiration.support") },
    { key: "finance", text: t("architect.inspiration.finance") },
    { key: "sales", text: t("architect.inspiration.sales") },
  ];

  return (
    <div className="flex h-full flex-col border-r bg-background">
      {/* Header bar */}
      <div className="flex items-center justify-between border-b px-4 py-3">
        <div className="flex items-center gap-2">
          <div className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground shadow-sm">
            <SparklesIcon className="size-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold">{t("architect.title")}</h2>
            <p className="hidden text-xs text-muted-foreground sm:block">
              {t("architect.subtitle")}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8 gap-1.5 text-xs"
            onClick={() => setShowHistory(!showHistory)}
            title={t("architect.sessionHistory")}
          >
            <HistoryIcon className="size-3.5" />
            <span className="hidden sm:inline">{t("architect.sessionHistory")}</span>
            <Badge variant="secondary" className="ml-0.5 px-1 py-0 text-[10px]">
              {sessions.length}
            </Badge>
          </Button>

          <Button
            type="button"
            size="sm"
            className="h-8 gap-1 text-xs"
            onClick={onNewSession}
          >
            <PlusIcon className="size-3.5" />
            <span>{t("architect.newSession")}</span>
          </Button>
        </div>
      </div>

      {/* History Drawer Overlay */}
      {showHistory && (
        <div className="border-b bg-muted/30 p-3 shadow-inner">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
              {t("architect.sessionHistory")}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="size-6"
              onClick={() => setShowHistory(false)}
            >
              <XIcon className="size-3.5" />
            </Button>
          </div>
          {sessions.length === 0 ? (
            <p className="py-2 text-center text-xs text-muted-foreground">
              {t("architect.emptySessions")}
            </p>
          ) : (
            <div className="max-h-48 space-y-1 overflow-y-auto">
              {sessions.map((sess) => (
                <div
                  key={sess.id}
                  className={`flex items-center justify-between rounded-md px-2.5 py-1.5 text-xs transition-colors ${
                    sess.id === activeSessionId
                      ? "bg-accent font-medium text-accent-foreground"
                      : "hover:bg-accent/50 text-foreground"
                  }`}
                >
                  <button
                    type="button"
                    className="flex-1 truncate text-left"
                    onClick={() => {
                      onSelectSession(sess.id);
                      setShowHistory(false);
                    }}
                  >
                    {sess.title || t("architect.newSession")}
                  </button>
                  <ConfirmButton
                    question={t("architect.deleteSessionConfirm")}
                    confirmLabel="Excluir"
                    variant="outline"
                    onConfirm={() => onDeleteSession(sess.id)}
                  >
                    <Trash2Icon className="size-3 text-muted-foreground hover:text-destructive" />
                  </ConfirmButton>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Chat Messages List */}
      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {messages.length === 0 ? (
          <div className="my-auto flex flex-col items-center justify-center py-8 text-center">
            <div className="mb-3 flex size-12 items-center justify-center rounded-full bg-primary/10 text-primary">
              <SparklesIcon className="size-6" />
            </div>
            <h3 className="text-base font-semibold">{t("architect.title")}</h3>
            <p className="mt-1 max-w-sm text-xs text-muted-foreground">
              {t("architect.emptyChatPrompt")}
            </p>

            {/* Quick Inspiration Chips */}
            <div className="mt-6 w-full max-w-md">
              <span className="mb-2 block text-left text-xs font-semibold text-muted-foreground">
                {t("architect.inspirationTitle")}:
              </span>
              <div className="space-y-2">
                {inspirationChips.map((chip) => (
                  <button
                    key={chip.key}
                    type="button"
                    className="w-full rounded-lg border border-border/80 bg-card p-2.5 text-left text-xs text-card-foreground shadow-xs transition-colors hover:border-primary/50 hover:bg-accent"
                    onClick={() => onSendMessage(chip.text)}
                  >
                    {chip.text}
                  </button>
                ))}
              </div>
            </div>
          </div>
        ) : (
          messages.map((msg, idx) => (
            <div
              key={idx}
              className={`flex items-start gap-3 ${
                msg.role === "user" ? "justify-end" : "justify-start"
              }`}
            >
              {msg.role === "assistant" && (
                <div className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/15 text-primary">
                  <SparklesIcon className="size-4" />
                </div>
              )}
              <div
                className={`max-w-[85%] rounded-lg px-3.5 py-2.5 ${
                  msg.role === "user"
                    ? "bg-primary text-primary-foreground"
                    : "border bg-card text-card-foreground shadow-xs"
                }`}
              >
                {msg.role === "user" ? (
                  <p className="whitespace-pre-wrap text-sm leading-relaxed">{msg.content}</p>
                ) : (
                  <div>{renderMarkdown(msg.content)}</div>
                )}
              </div>
            </div>
          ))
        )}

        {/* Thinking Indicator */}
        {sending && (
          <div className="flex items-center gap-3">
            <div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary/15 text-primary">
              <SparklesIcon className="size-4 animate-spin" />
            </div>
            <div className="rounded-lg border bg-card px-3.5 py-2 text-xs text-muted-foreground shadow-xs">
              <span className="inline-flex items-center gap-2">
                <span className="size-1.5 animate-ping rounded-full bg-primary" />
                {t("architect.thinking")}
              </span>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Input Form Bar */}
      <div className="border-t bg-card/60 p-3">
        <div className="flex items-end gap-2">
          <Textarea
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={t("architect.inputPlaceholder")}
            disabled={sending || !activeSessionId}
            rows={2}
            className="min-h-[44px] resize-none text-xs"
          />
          <Button
            type="button"
            size="icon"
            className="size-9 shrink-0"
            disabled={!inputValue.trim() || sending || !activeSessionId}
            onClick={handleSend}
            title={t("architect.send")}
          >
            <SendIcon className="size-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}
