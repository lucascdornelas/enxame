import { describe, expect, it } from "vitest";

import {
  isValidWorkspaceSlug,
  slugifyWorkspaceName,
} from "./workspaces";

describe("workspace helpers", () => {
  describe("slugifyWorkspaceName", () => {
    it("converts mixed case and spaces into lowercase hyphenated slug", () => {
      expect(slugifyWorkspaceName("Empresa Beta")).toBe("empresa-beta");
      expect(slugifyWorkspaceName("  Acme Corp 2026! ")).toBe("acme-corp-2026");
    });

    it("removes special characters and accents", () => {
      expect(slugifyWorkspaceName("Operação e Automação")).toBe("operacao-e-automacao");
    });

    it("handles repeated spaces and dashes", () => {
      expect(slugifyWorkspaceName("Foo --- Bar   Baz")).toBe("foo-bar-baz");
    });
  });

  describe("isValidWorkspaceSlug", () => {
    it("accepts valid alphanumeric slugs with hyphens", () => {
      expect(isValidWorkspaceSlug("default")).toBe(true);
      expect(isValidWorkspaceSlug("empresa-beta")).toBe(true);
      expect(isValidWorkspaceSlug("ws-123-prod")).toBe(true);
    });

    it("rejects invalid characters, uppercase, spaces and empty strings", () => {
      expect(isValidWorkspaceSlug("")).toBe(false);
      expect(isValidWorkspaceSlug("Empresa")).toBe(false);
      expect(isValidWorkspaceSlug("empresa beta")).toBe(false);
      expect(isValidWorkspaceSlug("empresa_beta")).toBe(false);
      expect(isValidWorkspaceSlug("empresa@beta")).toBe(false);
    });
  });
});
