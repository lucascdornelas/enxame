"use client";

import { ShieldAlertIcon } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { useI18n } from "@/i18n/context";
import {
  api,
  type ArchitectMessage,
  type ArchitectSessionSummary,
  type TemplateDetail,
} from "@/lib/api";
import { useCurrentMember } from "@/lib/use-current-member";

import { ArchitectChat } from "./architect-chat";
import { ArchitectPreview } from "./architect-preview";

export interface ArchitectClientProps {
  initialSessions?: ArchitectSessionSummary[];
  initialTemplate?: TemplateDetail | null;
}

export function ArchitectClient({
  initialSessions = [],
  initialTemplate = null,
}: ArchitectClientProps) {
  const { t } = useI18n();
  const { isBuilder, loading: memberLoading } = useCurrentMember();
  const [sessions, setSessions] = useState<ArchitectSessionSummary[]>(initialSessions);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(
    initialTemplate ? null : (initialSessions[0]?.id ?? null),
  );
  const [messages, setMessages] = useState<ArchitectMessage[]>(() => {
    if (initialTemplate) {
      return [
        {
          role: "assistant",
          content: t("architect.templatePreloaded", { template: initialTemplate.title }),
        },
      ];
    }
    return [];
  });
  const [draftYaml, setDraftYaml] = useState<string | null>(
    initialTemplate?.raw_yaml ?? initialSessions[0]?.draft_yaml ?? null,
  );
  const [activeTab, setActiveTab] = useState<"graph" | "yaml">("graph");
  const [sending, setSending] = useState(false);
  const [initialLoading, setInitialLoading] = useState(
    initialSessions.length === 0 && !initialTemplate,
  );

  const bootstrapped = useRef(false);

  const hydrateSession = useCallback(async (id: string) => {
    try {
      const detail = await api.getArchitectSession(id);
      setMessages(detail.messages || []);
      setDraftYaml(detail.draft_yaml);
    } catch {
      // Keep current state
    }
  }, []);

  // Initial bootstrap: create first session if empty, or hydrate first session
  useEffect(() => {
    if (bootstrapped.current) return;
    bootstrapped.current = true;

    async function init() {
      if (initialTemplate) {
        try {
          const created = await api.createArchitectSession({
            title: initialTemplate.title,
          });
          const patched = await api.patchArchitectSession(created.id, {
            draft_yaml: initialTemplate.raw_yaml,
          });

          const preloadedMsg: ArchitectMessage = {
            role: "assistant",
            content: t("architect.templatePreloaded", { template: initialTemplate.title }),
          };

          setSessions((prev) => [patched, ...prev.filter((s) => s.id !== patched.id)]);
          setActiveSessionId(patched.id);
          setDraftYaml(patched.draft_yaml);
          setMessages([preloadedMsg]);
        } catch {
          // Graceful fallback to initial sessions
        } finally {
          setInitialLoading(false);
        }
        return;
      }

      if (initialSessions.length === 0) {
        try {
          const created = await api.createArchitectSession({
            title: t("architect.newSession"),
          });
          setSessions([created]);
          setActiveSessionId(created.id);
          setMessages([]);
          setDraftYaml(null);
        } catch {
          // Graceful fallback
        } finally {
          setInitialLoading(false);
        }
      } else {
        const firstId = initialSessions[0].id;
        setActiveSessionId(firstId);
        await hydrateSession(firstId);
        setInitialLoading(false);
      }
    }

    init();
  }, [hydrateSession, initialSessions, initialTemplate, t]);

  const handleSelectSession = async (id: string) => {
    if (id === activeSessionId) return;
    setActiveSessionId(id);
    await hydrateSession(id);
  };

  const handleNewSession = async () => {
    try {
      const created = await api.createArchitectSession({
        title: t("architect.newSession"),
      });
      setSessions((prev) => [created, ...prev]);
      setActiveSessionId(created.id);
      setMessages([]);
      setDraftYaml(null);
    } catch {
      // Failed to create
    }
  };

  const handleDeleteSession = async (id: string) => {
    try {
      await api.deleteArchitectSession(id);
      const remaining = sessions.filter((s) => s.id !== id);
      setSessions(remaining);
      if (activeSessionId === id) {
        if (remaining.length > 0) {
          handleSelectSession(remaining[0].id);
        } else {
          handleNewSession();
        }
      }
    } catch {
      // Failed to delete
    }
  };

  const handleSendMessage = async (content: string) => {
    if (sending) return;

    let targetSessionId = activeSessionId;
    if (!targetSessionId) {
      try {
        const created = await api.createArchitectSession({
          title: content.slice(0, 40) || t("architect.newSession"),
        });
        setSessions((prev) => [created, ...prev.filter((s) => s.id !== created.id)]);
        setActiveSessionId(created.id);
        targetSessionId = created.id;
      } catch (err) {
        const errorMsg: ArchitectMessage = {
          role: "assistant",
          content: err instanceof Error ? err.message : t("architect.chatError"),
        };
        setMessages((prev) => [...prev, errorMsg]);
        return;
      }
    }

    // Optimistically show user message
    const userMsg: ArchitectMessage = { role: "user", content };
    setMessages((prev) => [...prev, userMsg]);
    setSending(true);

    try {
      const response = await api.chatArchitectSession(targetSessionId, content);
      const assistantMsg: ArchitectMessage = {
        role: "assistant",
        content: response.reply,
      };
      setMessages((prev) => [...prev, assistantMsg]);

      if (response.draft_yaml) {
        setDraftYaml(response.draft_yaml);
        // Update session in local list
        setSessions((prev) =>
          prev.map((s) =>
            s.id === targetSessionId ? { ...s, draft_yaml: response.draft_yaml } : s,
          ),
        );
      }
    } catch (err) {
      const errorMsg: ArchitectMessage = {
        role: "assistant",
        content: err instanceof Error ? err.message : t("architect.chatError"),
      };
      setMessages((prev) => [...prev, errorMsg]);
    } finally {
      setSending(false);
    }
  };

  // RBAC Access Restriction: Builder and Admin only
  if (!memberLoading && !isBuilder) {
    return (
      <div className="flex h-[calc(100vh-8rem)] flex-col items-center justify-center rounded-xl border border-dashed bg-card/50 p-8 text-center">
        <ShieldAlertIcon className="mb-3 size-10 text-muted-foreground" />
        <h3 className="text-base font-semibold">{t("architect.restrictedAccess")}</h3>
        <p className="mt-1 max-w-sm text-xs text-muted-foreground">
          {t("architect.restrictedAccessDesc")}
        </p>
      </div>
    );
  }

  if (initialLoading || memberLoading) {
    return (
      <div className="flex h-[calc(100vh-8rem)] items-center justify-center">
        <p className="text-xs text-muted-foreground">{t("architect.loading")}</p>
      </div>
    );
  }

  return (
    <div className="flex h-[calc(100vh-6rem)] flex-col overflow-hidden rounded-xl border bg-background shadow-xs lg:flex-row">
      {/* Left Pane: Chat */}
      <div className="h-1/2 w-full lg:h-full lg:w-1/2">
        <ArchitectChat
          messages={messages}
          sending={sending}
          sessions={sessions}
          activeSessionId={activeSessionId}
          onSendMessage={handleSendMessage}
          onSelectSession={handleSelectSession}
          onNewSession={handleNewSession}
          onDeleteSession={handleDeleteSession}
        />
      </div>

      {/* Right Pane: Live Topology Preview */}
      <div className="h-1/2 w-full border-t lg:h-full lg:w-1/2 lg:border-t-0">
        <ArchitectPreview
          draftYaml={draftYaml}
          activeTab={activeTab}
          onTabChange={setActiveTab}
        />
      </div>
    </div>
  );
}
