import { describe, expect, it } from "vitest";

import { computeMemberPermissions } from "./use-current-member";

describe("useCurrentMember permission matrix", () => {
  it("admin has all permissions enabled", () => {
    const perms = computeMemberPermissions("admin");
    expect(perms.isAdmin).toBe(true);
    expect(perms.isBuilder).toBe(true);
    expect(perms.isOperator).toBe(true);
    expect(perms.isViewer).toBe(true);
    expect(perms.canManageMembers).toBe(true);
    expect(perms.canEditTopology).toBe(true);
    expect(perms.canDelete).toBe(true);
    expect(perms.canViewSecrets).toBe(true);
  });

  it("builder can edit topology and delete, but cannot manage members or view secrets", () => {
    const perms = computeMemberPermissions("builder");
    expect(perms.isAdmin).toBe(false);
    expect(perms.isBuilder).toBe(true);
    expect(perms.isOperator).toBe(true);
    expect(perms.isViewer).toBe(true);
    expect(perms.canManageMembers).toBe(false);
    expect(perms.canEditTopology).toBe(true);
    expect(perms.canDelete).toBe(true);
    expect(perms.canViewSecrets).toBe(false);
  });

  it("operator has operator & viewer rights, but cannot edit topology, delete or manage members", () => {
    const perms = computeMemberPermissions("operator");
    expect(perms.isAdmin).toBe(false);
    expect(perms.isBuilder).toBe(false);
    expect(perms.isOperator).toBe(true);
    expect(perms.isViewer).toBe(true);
    expect(perms.canManageMembers).toBe(false);
    expect(perms.canEditTopology).toBe(false);
    expect(perms.canDelete).toBe(false);
    expect(perms.canViewSecrets).toBe(false);
  });

  it("viewer has only viewer rights", () => {
    const perms = computeMemberPermissions("viewer");
    expect(perms.isAdmin).toBe(false);
    expect(perms.isBuilder).toBe(false);
    expect(perms.isOperator).toBe(false);
    expect(perms.isViewer).toBe(true);
    expect(perms.canManageMembers).toBe(false);
    expect(perms.canEditTopology).toBe(false);
    expect(perms.canDelete).toBe(false);
    expect(perms.canViewSecrets).toBe(false);
  });

  it("null role has no permissions", () => {
    const perms = computeMemberPermissions(null);
    expect(perms.isAdmin).toBe(false);
    expect(perms.isBuilder).toBe(false);
    expect(perms.isOperator).toBe(false);
    expect(perms.isViewer).toBe(false);
    expect(perms.canManageMembers).toBe(false);
    expect(perms.canEditTopology).toBe(false);
    expect(perms.canDelete).toBe(false);
    expect(perms.canViewSecrets).toBe(false);
  });
});
