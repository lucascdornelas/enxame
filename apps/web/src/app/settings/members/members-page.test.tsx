import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { I18nProvider } from "@/i18n/context";
import enUS from "@/i18n/en-US.json";
import ptBR from "@/i18n/pt-BR.json";
import { AppSidebar } from "@/components/app-sidebar";
import WorkspaceMembersPage from "./page";

// Mock useCurrentMember
vi.mock("@/lib/use-current-member", () => ({
  useCurrentMember: () => ({
    user: {
      id: "usr-admin-1",
      email: "admin@corp.com",
      name: "Admin User",
      created_at: "2026-09-19T12:00:00Z",
      active_workspace_id: "ws-1",
      active_role: "admin",
      memberships: [{ workspace_id: "ws-1", role: "admin" }],
    },
    role: "admin",
    loading: false,
    isAdmin: true,
    isBuilder: true,
    isOperator: true,
    isViewer: true,
    canManageMembers: true,
    canEditTopology: true,
    canDelete: true,
    canViewSecrets: true,
    refetch: vi.fn(),
  }),
}));

// Mock next/navigation
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings/members",
  useRouter: () => ({
    push: vi.fn(),
    refresh: vi.fn(),
  }),
}));

function renderWithI18n(
  node: React.ReactNode,
  locale: "pt-BR" | "en-US" = "pt-BR",
) {
  const dictionary = locale === "pt-BR" ? ptBR : enUS;
  return renderToStaticMarkup(
    <I18nProvider value={{ locale, dictionary }}>{node}</I18nProvider>,
  );
}

describe("WorkspaceMembersPage and AppSidebar UI components", () => {
  it("renders the members page with title, subtitle, and invite button for admin", () => {
    const html = renderWithI18n(<WorkspaceMembersPage />, "pt-BR");

    expect(html).toContain("Equipe &amp; Membros");
    expect(html).toContain("Gerencie colaboradores e permissões de acesso deste workspace.");
    expect(html).toContain("Convidar Membro");
    expect(html).toContain("Loading members...");
  });

  it("renders English localization on members page", () => {
    const html = renderWithI18n(<WorkspaceMembersPage />, "en-US");

    expect(html).toContain("Team &amp; Members");
    expect(html).toContain("Manage collaborators and access roles for this workspace.");
    expect(html).toContain("Invite Member");
    expect(html).toContain("Loading members...");
  });

  it("renders AppSidebar with members item in navigation", () => {
    const html = renderWithI18n(
      <AppSidebar locale="pt-BR" theme="system" dictionary={ptBR} />,
      "pt-BR",
    );

    expect(html).toContain("Membros");
    expect(html).toContain("/settings/members");
  });
});
