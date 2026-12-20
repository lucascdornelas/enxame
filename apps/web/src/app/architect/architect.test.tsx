import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";
import ptBR from "@/i18n/pt-BR.json";
import type { ArchitectMessage, ArchitectSessionSummary } from "@/lib/api";
import type { CurrentUserResponse } from "@/lib/auth";
import { ArchitectChat } from "./architect-chat";
import { ArchitectClient } from "./architect-client";
import { ArchitectPreview } from "./architect-preview";

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: vi.fn(),
    refresh: vi.fn(),
  }),
}));

vi.mock("@/lib/use-current-member", () => ({
  useCurrentMember: vi.fn(() => ({
    user: { id: "u-1", email: "builder@test.com" },
    role: "builder",
    loading: false,
    isAdmin: false,
    isBuilder: true,
    isOperator: false,
    isViewer: false,
    canManageMembers: false,
    canEditTopology: true,
    canDelete: true,
    canViewSecrets: true,
    refetch: vi.fn(),
  })),
}));

function renderWithI18n(node: React.ReactNode, locale: "pt-BR" | "en-US" = "pt-BR") {
  const dictionary = locale === "pt-BR" ? ptBR : enUS;
  return renderToStaticMarkup(
    <I18nProvider value={{ locale, dictionary }}>
      {node}
    </I18nProvider>,
  );
}

describe("ArchitectChat component", () => {
  const mockSessions: ArchitectSessionSummary[] = [
    {
      id: "sess-1",
      workspace_id: "ws-1",
      title: "Suporte N1 & Cobrança",
      draft_yaml: null,
      created_at: "2026-09-20T00:00:00Z",
      updated_at: "2026-09-20T00:00:00Z",
    },
  ];

  it("renders inspiration chips when message history is empty", () => {
    const html = renderWithI18n(
      <ArchitectChat
        messages={[]}
        sending={false}
        sessions={mockSessions}
        activeSessionId="sess-1"
        onSendMessage={vi.fn()}
        onSelectSession={vi.fn()}
        onNewSession={vi.fn()}
        onDeleteSession={vi.fn()}
      />,
    );

    expect(html).toContain("Sugestões de partida rápida");
    expect(html).toContain("Equipe de atendimento com triagem N1");
  });

  it("renders message history with user and assistant turns", () => {
    const messages: ArchitectMessage[] = [
      { role: "user", content: "Preciso de um agente de triagem." },
      { role: "assistant", content: "Aqui está a estrutura de triagem proposta." },
    ];

    const html = renderWithI18n(
      <ArchitectChat
        messages={messages}
        sending={false}
        sessions={mockSessions}
        activeSessionId="sess-1"
        onSendMessage={vi.fn()}
        onSelectSession={vi.fn()}
        onNewSession={vi.fn()}
        onDeleteSession={vi.fn()}
      />,
    );

    expect(html).toContain("Preciso de um agente de triagem.");
    expect(html).toContain("Aqui está a estrutura de triagem proposta.");
    expect(html).not.toContain("Sugestões de partida rápida");
  });

  it("renders thinking indicator when sending is true", () => {
    const html = renderWithI18n(
      <ArchitectChat
        messages={[{ role: "user", content: "Gerar arquitetura" }]}
        sending={true}
        sessions={mockSessions}
        activeSessionId="sess-1"
        onSendMessage={vi.fn()}
        onSelectSession={vi.fn()}
        onNewSession={vi.fn()}
        onDeleteSession={vi.fn()}
      />,
    );

    expect(html).toContain("O arquiteto está raciocinando e projetando...");
  });
});

describe("ArchitectPreview component", () => {
  it("renders empty state placeholder when draftYaml is empty", () => {
    const html = renderWithI18n(
      <ArchitectPreview
        draftYaml={null}
        activeTab="graph"
        onTabChange={vi.fn()}
      />,
    );

    expect(html).toContain("Nenhum blueprint gerado ainda");
    expect(html).toContain("Copiar YAML");
  });

  it("renders raw YAML block when activeTab is yaml", () => {
    const yaml = "version: '3.0'\nmetadata:\n  name: Test Swarm";
    const html = renderWithI18n(
      <ArchitectPreview
        draftYaml={yaml}
        activeTab="yaml"
        onTabChange={vi.fn()}
      />,
    );

    expect(html).toContain("Test Swarm");
    expect(html).toContain("version: &#x27;3.0&#x27;");
  });
});

describe("ArchitectClient component", () => {
  it("renders the split view layout for builder users", () => {
    const html = renderWithI18n(
      <ArchitectClient
        initialSessions={[
          {
            id: "sess-1",
            workspace_id: "ws-1",
            title: "Support Swarm",
            draft_yaml: null,
            created_at: "2026-09-20T00:00:00Z",
            updated_at: "2026-09-20T00:00:00Z",
          },
        ]}
      />,
    );

    // Left pane (Chat)
    expect(html).toContain("Solution Architect");
    expect(html).toContain("Sugestões de partida rápida");
    // Right pane (Preview)
    expect(html).toContain("Pré-visualização da Topologia");
    expect(html).toContain("Nenhum blueprint gerado ainda");
  });

  it("renders restricted access message when user is not builder", async () => {
    const { useCurrentMember } = await import("@/lib/use-current-member");
    vi.mocked(useCurrentMember).mockReturnValueOnce({
      user: { id: "u-viewer", email: "viewer@test.com" } as unknown as CurrentUserResponse,
      role: "viewer",
      loading: false,
      isAdmin: false,
      isBuilder: false,
      isOperator: false,
      isViewer: true,
      canManageMembers: false,
      canEditTopology: false,
      canDelete: false,
      canViewSecrets: false,
      refetch: vi.fn(),
    });

    const html = renderWithI18n(<ArchitectClient initialSessions={[]} />);

    expect(html).toContain("Acesso Restrito");
    expect(html).toContain("Apenas desenvolvedores e administradores podem acessar o Solution Architect.");
  });

  it("renders with initial template preloaded when initialTemplate is passed", () => {
    const mockTemplate = {
      slug: "sdr-qualificacao-agendamento",
      title: "SDR B2B Autônomo",
      summary: "Qualifica leads inbound.",
      category: "Vendas",
      difficulty: "Intermediário",
      estimated_setup_time: "5 min",
      required_integrations: ["HubSpot"],
      roi_highlight: "ROI 40%",
      tags: ["vendas"],
      raw_yaml: `
version: "3.0"
agents:
  - name: sdr-agent
`,
      variables: [],
      blueprint: {},
      architecture_preview: { nodes: [], edges: [] },
    };

    const html = renderWithI18n(
      <ArchitectClient
        initialSessions={[]}
        initialTemplate={mockTemplate}
      />,
    );

    expect(html).toContain("Solution Architect");
    expect(html).toContain("SDR B2B Autônomo");
    expect(html).toContain("Aplicar Estrutura");
    // Verify Apply Structure is enabled because template YAML is preloaded
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*title="Aplicar Estrutura"/);
  });
});

