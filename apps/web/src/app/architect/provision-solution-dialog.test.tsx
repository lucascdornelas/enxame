import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";
import ptBR from "@/i18n/pt-BR.json";
import { ArchitectPreview } from "./architect-preview";
import { ProvisionSolutionDialog } from "./provision-solution-dialog";

vi.mock("next/navigation", () => ({
  useRouter: () => ({
    push: vi.fn(),
    refresh: vi.fn(),
  }),
}));

vi.mock("radix-ui", async (importOriginal) => {
  const actual = await importOriginal<typeof import("radix-ui")>();
  return {
    ...actual,
    Dialog: {
      ...actual.Dialog,
      Portal: ({ children }: { children: React.ReactNode }) => <>{children}</>,
    },
  };
});

function renderWithI18n(node: React.ReactNode, locale: "pt-BR" | "en-US" = "pt-BR") {
  const dictionary = locale === "pt-BR" ? ptBR : enUS;
  return renderToStaticMarkup(
    <I18nProvider value={{ locale, dictionary }}>
      {node}
    </I18nProvider>,
  );
}

describe("ProvisionSolutionDialog component", () => {
  const SAMPLE_YAML_WITH_VARS = `
version: "3.0"
variables:
  - name: STRIPE_SECRET_KEY
    description: "Production Stripe key"
    required: true
    secret: true
  - name: NOTIFY_EMAIL
    description: "Notification recipient"
    default: "ops@company.com"
    required: false
    secret: false
agents:
  - name: billing-agent
`;

  const SAMPLE_YAML_NO_VARS = `
version: "3.0"
agents:
  - name: helper-bot
`;

  it("renders dialog header and destination options when open", () => {
    const html = renderWithI18n(
      <ProvisionSolutionDialog
        open={true}
        onOpenChange={vi.fn()}
        draftYaml={SAMPLE_YAML_WITH_VARS}
      />,
    );

    expect(html).toContain("Provisionamento de Solução");
    expect(html).toContain("Destino do Provisionamento");
    expect(html).toContain("Aplicar no Workspace atual");
    expect(html).toContain("Criar e aplicar em novo Workspace");
    expect(html).toContain("Confirmar e Provisionar");
  });

  it("extracts and renders variable input fields with badges", () => {
    const html = renderWithI18n(
      <ProvisionSolutionDialog
        open={true}
        onOpenChange={vi.fn()}
        draftYaml={SAMPLE_YAML_WITH_VARS}
      />,
    );

    expect(html).toContain("STRIPE_SECRET_KEY");
    expect(html).toContain("Production Stripe key");
    expect(html).toContain("Segredo");
    expect(html).toContain("Obrigatório");
    expect(html).toContain("NOTIFY_EMAIL");
    expect(html).toContain("Notification recipient");
  });

  it("renders empty variables callout when blueprint has no variables", () => {
    const html = renderWithI18n(
      <ProvisionSolutionDialog
        open={true}
        onOpenChange={vi.fn()}
        draftYaml={SAMPLE_YAML_NO_VARS}
      />,
    );

    expect(html).toContain("Nenhuma variável necessária para este blueprint.");
  });

  it("renders in English locale when selected", () => {
    const html = renderWithI18n(
      <ProvisionSolutionDialog
        open={true}
        onOpenChange={vi.fn()}
        draftYaml={SAMPLE_YAML_WITH_VARS}
      />,
      "en-US",
    );

    expect(html).toContain("Provision Solution");
    expect(html).toContain("Apply to current workspace");
    expect(html).toContain("Create and apply to new workspace");
    expect(html).toContain("Confirm &amp; Provision");
  });
});

describe("ArchitectPreview Apply Structure action", () => {
  it("renders Apply Structure button disabled when draftYaml is null", () => {
    const html = renderWithI18n(
      <ArchitectPreview
        draftYaml={null}
        activeTab="graph"
        onTabChange={vi.fn()}
      />,
    );

    expect(html).toContain("Aplicar Estrutura");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*title="Aplicar Estrutura"/);
  });

  it("renders Apply Structure button enabled when draftYaml exists", () => {
    const sampleYaml = "version: '3.0'\nagents:\n  - name: bot";
    const html = renderWithI18n(
      <ArchitectPreview
        draftYaml={sampleYaml}
        activeTab="graph"
        onTabChange={vi.fn()}
      />,
    );

    expect(html).toContain("Aplicar Estrutura");
    expect(html).not.toMatch(/<button[^>]*disabled=""[^>]*title="Aplicar Estrutura"/);
  });
});
