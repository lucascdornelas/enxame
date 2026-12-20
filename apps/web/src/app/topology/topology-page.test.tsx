import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";
import ptBR from "@/i18n/pt-BR.json";
import { api } from "@/lib/api";
import TopologyPage from "./page";

vi.mock("@/lib/api", () => ({
  api: {
    topology: vi.fn(async () => ({
      nodes: [
        {
          kind: "agent",
          id: "agent-1",
          name: "Triage Bot",
          status: "active",
          provider: "google",
          model: "gemini-3.5-flash",
          tool_count: 0,
          knowledge_base_count: 0,
          subagent_count: 0,
        },
      ],
      edges: [],
    })),
  },
}));

vi.mock("@/i18n/server", () => ({
  messages: async () => ({
    locale: "pt-BR",
    dictionary: ptBR,
  }),
}));

vi.mock("./topology-graph", () => ({
  TopologyGraph: () => <div data-testid="topology-graph" />,
}));

vi.mock("./import-blueprint-dialog", () => ({
  ImportBlueprintDialog: () => <button type="button">Importar Blueprint</button>,
}));

vi.mock("./export-blueprint-button", () => ({
  ExportBlueprintButton: () => <button type="button">Exportar Blueprint</button>,
}));

describe("TopologyPage component", () => {
  it("renders header action with Design with AI button pointing to /architect", async () => {
    const pageNode = await TopologyPage();
    const html = renderToStaticMarkup(
      <I18nProvider value={{ locale: "pt-BR", dictionary: ptBR }}>
        {pageNode}
      </I18nProvider>,
    );

    expect(html).toContain("Projetar com IA");
    expect(html).toContain('href="/architect"');
    expect(html).toContain("Importar Blueprint");
    expect(html).toContain("Exportar Blueprint");
  });
});
