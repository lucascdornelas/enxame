import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";
import ptBR from "@/i18n/pt-BR.json";
import type { Channel, Thread } from "@/lib/api";
import { ThreadsInbox } from "./threads-inbox";

function renderInbox(node: React.ReactNode, locale: "pt-BR" | "en-US" = "pt-BR") {
  const dictionary = locale === "pt-BR" ? ptBR : enUS;
  return renderToStaticMarkup(
    <I18nProvider value={{ locale, dictionary }}>
      {node}
    </I18nProvider>,
  );
}

describe("ThreadsInbox Handoff & Operator Reply", () => {
  const channel: Channel = {
    id: "ch-1",
    name: "Suporte WhatsApp",
    type: "whatsapp",
    mode: "autonomous",
    status: "active",
    agent_id: "ag-1",
    is_sandbox: false,
    credentials: {},
    created_at: "2026-09-15T10:00:00Z",
    updated_at: "2026-09-15T10:00:00Z",
  };

  const agentThread: Thread = {
    id: "th-agent",
    workspace_id: "ws-1",
    channel_id: "ch-1",
    external_contact_id: "+5511999999999",
    contact_metadata: { name: "Cliente Carlos" },
    status: "open",
    assigned_to: "agent",
    last_message_at: "2026-09-16T12:00:00Z",
    created_at: "2026-09-16T11:00:00Z",
    updated_at: "2026-09-16T12:00:00Z",
  };

  const humanThread: Thread = {
    id: "th-human",
    workspace_id: "ws-1",
    channel_id: "ch-1",
    external_contact_id: "+5511888888888",
    contact_metadata: { name: "Cliente Ana" },
    status: "open",
    assigned_to: "human",
    last_message_at: "2026-09-16T12:30:00Z",
    created_at: "2026-09-16T11:00:00Z",
    updated_at: "2026-09-16T12:30:00Z",
  };

  it("renders Takeover action and AI Agent notice when thread is handled by agent", () => {
    const html = renderInbox(
      <ThreadsInbox
        initialThreads={[agentThread]}
        channels={[channel]}
        workspaceId="ws-1"
      />,
      "pt-BR",
    );

    expect(html).toContain("Assumir Atendimento");
    expect(html).toContain("Agente IA");
    expect(html).toContain("Esta conversa está sendo atendida automaticamente pelo Agente de IA.");
    expect(html).not.toContain("Devolver ao Agente");
  });

  it("renders Return to Agent action and reply input when thread is handled by human operator", () => {
    const html = renderInbox(
      <ThreadsInbox
        initialThreads={[humanThread]}
        channels={[channel]}
        workspaceId="ws-1"
      />,
      "pt-BR",
    );

    expect(html).toContain("Devolver ao Agente");
    expect(html).toContain("Operador");
    expect(html).toContain("Digite uma resposta para o cliente...");
    expect(html).toContain("Enviar");
    expect(html).not.toContain("Esta conversa está sendo atendida automaticamente");
  });

  it("renders correctly in English locale", () => {
    const html = renderInbox(
      <ThreadsInbox
        initialThreads={[agentThread]}
        channels={[channel]}
        workspaceId="ws-1"
      />,
      "en-US",
    );

    expect(html).toContain("Take Over");
    expect(html).toContain("AI Agent");
    expect(html).toContain("This conversation is currently handled autonomously by the AI Agent.");
  });
});
