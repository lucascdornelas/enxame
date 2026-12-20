import { describe, expect, test } from "vitest";

import type { TemplateSummary } from "./api";

const sampleTemplates: TemplateSummary[] = [
  {
    slug: "sdr-qualificacao-agendamento",
    title: "SDR B2B Autônomo com Enriquecimento e Agendamento",
    summary: "Captura leads inbound, enriquece dados via CRM e agenda reunião.",
    category: "Vendas",
    difficulty: "Intermediário",
    estimated_setup_time: "5 minutos",
    required_integrations: ["Google Calendar", "HubSpot", "Slack"],
    roi_highlight: "Aumente as taxas de conversão em 40%.",
    tags: ["vendas", "sdr", "qualificacao"],
  },
  {
    slug: "conciliacao-fiscal-bancaria",
    title: "Conciliação e Auditoria Autônoma de Notas e Extratos",
    summary: "Audita XMLs de notas fiscais e cruza lançamentos bancários com ERP.",
    category: "Financeiro",
    difficulty: "Avançado",
    estimated_setup_time: "15 minutos",
    required_integrations: ["ERP Bancário", "Slack"],
    roi_highlight: "Economize mais de 80 horas mensais.",
    tags: ["financeiro", "conciliacao", "nfe"],
  },
  {
    slug: "onboarding-buddy-rh",
    title: "Copiloto de Onboarding e Dúvidas Corporativas",
    summary: "Atende novos funcionários com RAG de políticas internas e benefícios.",
    category: "RH",
    difficulty: "Iniciante",
    estimated_setup_time: "5 minutos",
    required_integrations: ["Slack", "HRIS"],
    roi_highlight: "Reduza em 80% as dúvidas repetitivas.",
    tags: ["rh", "onboarding"],
  },
];

describe("template filtering logic", () => {
  test("filters by category", () => {
    const vendas = sampleTemplates.filter(
      (t) => t.category.toLowerCase() === "vendas".toLowerCase(),
    );
    expect(vendas).toHaveLength(1);
    expect(vendas[0].slug).toBe("sdr-qualificacao-agendamento");
  });

  test("filters by text search in title, summary, or integrations", () => {
    const query = "hubspot".toLowerCase();
    const results = sampleTemplates.filter(
      (t) =>
        t.title.toLowerCase().includes(query) ||
        t.summary.toLowerCase().includes(query) ||
        t.required_integrations.some((i) => i.toLowerCase().includes(query)),
    );
    expect(results).toHaveLength(1);
    expect(results[0].slug).toBe("sdr-qualificacao-agendamento");
  });

  test("filters by tag search", () => {
    const query = "nfe".toLowerCase();
    const results = sampleTemplates.filter((t) =>
      t.tags.some((tag) => tag.toLowerCase().includes(query)),
    );
    expect(results).toHaveLength(1);
    expect(results[0].slug).toBe("conciliacao-fiscal-bancaria");
  });
});
