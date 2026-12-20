import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";
import ptBR from "@/i18n/pt-BR.json";
import type { TemplateSummary } from "@/lib/api";
import { TemplateCard } from "./template-card";

function renderWithI18n(node: React.ReactNode, locale: "pt-BR" | "en-US" = "pt-BR") {
  const dictionary = locale === "pt-BR" ? ptBR : enUS;
  return renderToStaticMarkup(
    <I18nProvider value={{ locale, dictionary }}>
      {node}
    </I18nProvider>,
  );
}

describe("TemplateCard component", () => {
  const mockTemplate: TemplateSummary = {
    slug: "sdr-qualificacao-agendamento",
    title: "SDR B2B Autônomo",
    summary: "Qualifica leads e agenda reuniões no Google Calendar.",
    category: "Vendas",
    difficulty: "Intermediário",
    estimated_setup_time: "5 min",
    required_integrations: ["Google Calendar", "HubSpot"],
    roi_highlight: "Aumento de 40% em conversão",
    tags: ["vendas", "sdr"],
  };

  it("renders card with details, use template, and customize with AI shortcut", () => {
    const html = renderWithI18n(
      <TemplateCard
        template={mockTemplate}
        onPreview={vi.fn()}
        onUse={vi.fn()}
      />,
    );

    expect(html).toContain("SDR B2B Autônomo");
    expect(html).toContain("Visualizar Detalhes");
    expect(html).toContain("Usar Este Template");
    expect(html).toContain("Customizar com IA");
    expect(html).toContain('href="/architect?template=sdr-qualificacao-agendamento"');
  });

  it("renders customize with AI shortcut in English", () => {
    const html = renderWithI18n(
      <TemplateCard
        template={mockTemplate}
        onPreview={vi.fn()}
        onUse={vi.fn()}
      />,
      "en-US",
    );

    expect(html).toContain("Customize with AI");
    expect(html).toContain('href="/architect?template=sdr-qualificacao-agendamento"');
  });
});
