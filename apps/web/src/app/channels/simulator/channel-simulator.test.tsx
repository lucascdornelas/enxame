import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";
import ptBR from "@/i18n/pt-BR.json";
import type { Channel } from "@/lib/api";
import { ChannelSimulator } from "./channel-simulator";

function renderSimulator(
  node: React.ReactNode,
  locale: "pt-BR" | "en-US" = "pt-BR",
) {
  const dictionary = locale === "pt-BR" ? ptBR : enUS;
  return renderToStaticMarkup(
    <I18nProvider value={{ locale, dictionary }}>{node}</I18nProvider>,
  );
}

describe("ChannelSimulator Interactive Smartphone Component", () => {
  const sampleChannels: Channel[] = [
    {
      id: "ch-wa-sandbox",
      name: "WhatsApp Sandbox",
      type: "whatsapp",
      mode: "autonomous",
      status: "active",
      agent_id: "agent-1",
      is_sandbox: true,
      credentials: {},
      created_at: "2026-09-16T12:00:00Z",
      updated_at: "2026-09-16T12:00:00Z",
    },
    {
      id: "ch-tg-live",
      name: "Telegram Suporte",
      type: "telegram",
      mode: "autonomous",
      status: "active",
      agent_id: "agent-2",
      is_sandbox: false,
      credentials: {},
      created_at: "2026-09-16T12:00:00Z",
      updated_at: "2026-09-16T12:00:00Z",
    },
  ];

  it("renders the smartphone frame, status bar, and controls", () => {
    const html = renderSimulator(
      <ChannelSimulator
        channels={sampleChannels}
        initialChannelId="ch-wa-sandbox"
        initialContactId="+5511999999999"
        workspaceId="ws-1"
      />,
      "pt-BR",
    );

    // Smartphone container
    expect(html).toContain('data-slot="smartphone-mockup"');
    // Title and intro
    expect(html).toContain("Simulador de Canais");
    // Channel select and contact
    expect(html).toContain("+5511999999999");
    expect(html).toContain("WhatsApp Sandbox");
    // Testing guide
    expect(html).toContain("Como Testar Agentes &amp; Handoff");
    expect(html).toContain("Homologação com Canais Reais");
    expect(html).toContain("cloudflared tunnel");
  });

  it("renders correctly in English", () => {
    const html = renderSimulator(
      <ChannelSimulator
        channels={sampleChannels}
        initialChannelId="ch-wa-sandbox"
        initialContactId="+5511999999999"
        workspaceId="ws-1"
      />,
      "en-US",
    );

    expect(html).toContain("Channel Simulator");
    expect(html).toContain("Interactive Test Client");
    expect(html).toContain("How to Test Agents &amp; Handoff");
    expect(html).toContain("Staging with Real Channels");
  });

  it("displays prompt when no channels are registered", () => {
    const html = renderSimulator(
      <ChannelSimulator channels={[]} workspaceId="ws-1" />,
      "pt-BR",
    );

    expect(html).toContain("Nenhum canal ativo cadastrado.");
    expect(html).toContain("Crie um canal com a opção Sandbox ativada");
  });

  it("renders action shortcuts and phone input bar with mic and attachment buttons", () => {
    const html = renderSimulator(
      <ChannelSimulator
        channels={sampleChannels}
        initialChannelId="ch-wa-sandbox"
        initialContactId="+5511999999999"
        workspaceId="ws-1"
      />,
      "pt-BR",
    );

    // New conversation button
    expect(html).toContain("Nova conversa");
    // Message input placeholder
    expect(html).toContain('placeholder="Mensagem..."');
    // File input for image attachments
    expect(html).toContain('type="file"');
    expect(html).toContain('accept="image/*"');
    // Start simulation prompt inside empty chat
    expect(html).toContain("Inicie a simulação");
  });
});
