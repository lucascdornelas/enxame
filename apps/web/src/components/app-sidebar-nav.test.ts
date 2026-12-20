import { describe, expect, it } from "vitest";

import {
  getSidebarGroupsForRole,
  isRoleAllowed,
  isRouteActive,
  SIDEBAR_GROUPS,
  type SidebarItem,
} from "./app-sidebar-nav";

describe("Sidebar navigation logic", () => {
  it("defines 5 logical groups covering the product domains", () => {
    expect(SIDEBAR_GROUPS).toHaveLength(5);
    const groupKeys = SIDEBAR_GROUPS.map((g) => g.key);
    expect(groupKeys).toEqual(["overview", "service", "automation", "solutions", "settings"]);
  });

  it("includes all main operational routes across groups", () => {
    const allItems: SidebarItem[] = SIDEBAR_GROUPS.flatMap((g) => g.items);
    const hrefs = allItems.map((item) => item.href);

    expect(hrefs).toContain("/");
    expect(hrefs).toContain("/topology");
    expect(hrefs).toContain("/channels");
    expect(hrefs).toContain("/threads");
    expect(hrefs).toContain("/contacts");
    expect(hrefs).toContain("/agents");
    expect(hrefs).toContain("/tools");
    expect(hrefs).toContain("/triggers");
    expect(hrefs).toContain("/knowledge-bases");
    expect(hrefs).toContain("/architect");
    expect(hrefs).toContain("/templates");
    expect(hrefs).toContain("/settings/members");
  });

  it("includes /architect under solutions restricted to builder", () => {
    const solutionsGroup = SIDEBAR_GROUPS.find((g) => g.key === "solutions");
    expect(solutionsGroup).toBeDefined();
    const architectItem = solutionsGroup?.items.find((item) => item.href === "/architect");
    expect(architectItem).toBeDefined();
    expect(architectItem?.labelKey).toBe("nav.architect");
    expect(architectItem?.minRole).toBe("builder");
  });

  it("prioritizes service group at the top for operators", () => {
    const operatorGroups = getSidebarGroupsForRole("operator");
    expect(operatorGroups[0].key).toBe("service");
  });

  it("checks role allowances based on RBAC hierarchy", () => {
    expect(isRoleAllowed("admin", "admin")).toBe(true);
    expect(isRoleAllowed("builder", "admin")).toBe(false);
    expect(isRoleAllowed("builder", "builder")).toBe(true);
    expect(isRoleAllowed("operator", "builder")).toBe(false);
    expect(isRoleAllowed("operator", "operator")).toBe(true);
    expect(isRoleAllowed("viewer", "operator")).toBe(false);
    expect(isRoleAllowed("viewer", "viewer")).toBe(true);
    expect(isRoleAllowed(null, "viewer")).toBe(false);
    expect(isRoleAllowed("viewer", undefined)).toBe(true);
  });

  describe("isRouteActive", () => {
    it("matches root dashboard only when path is exactly /", () => {
      expect(isRouteActive("/", "/")).toBe(true);
      expect(isRouteActive("/", "/agents")).toBe(false);
      expect(isRouteActive("/", "/tools")).toBe(false);
    });

    it("matches agents section for /agents and agent detail pages", () => {
      expect(isRouteActive("/agents", "/agents")).toBe(true);
      expect(isRouteActive("/agents", "/agents/agent-123")).toBe(true);
      expect(isRouteActive("/agents", "/agents/new")).toBe(true);
    });

    it("matches agents section for run pages because runs belong to agents", () => {
      expect(isRouteActive("/agents", "/runs/run-xyz")).toBe(true);
    });

    it("matches standard sections when path starts with the href", () => {
      expect(isRouteActive("/tools", "/tools")).toBe(true);
      expect(isRouteActive("/tools", "/tools/new")).toBe(true);
      expect(isRouteActive("/tools", "/templates")).toBe(false);

      expect(isRouteActive("/channels", "/channels")).toBe(true);
      expect(isRouteActive("/channels", "/channels/wh-1")).toBe(true);
      expect(isRouteActive("/channels", "/threads")).toBe(false);

      expect(isRouteActive("/templates", "/templates")).toBe(true);
      expect(isRouteActive("/topology", "/topology")).toBe(true);
    });
  });
});
