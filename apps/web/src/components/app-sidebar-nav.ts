import type { LucideIcon } from "lucide-react";
import {
  BotIcon,
  DatabaseIcon,
  FolderGit2Icon,
  LayoutDashboardIcon,
  MessagesSquareIcon,
  NetworkIcon,
  RadioIcon,
  SparklesIcon,
  UserCogIcon,
  UsersIcon,
  WrenchIcon,
  ZapIcon,
} from "lucide-react";

import type { MessageKey } from "@/i18n/dictionaries";
import type { WorkspaceRole } from "@/lib/api";

export interface SidebarItem {
  href: string;
  labelKey: MessageKey;
  icon: LucideIcon;
  exact?: boolean;
  minRole?: WorkspaceRole;
}

export interface SidebarGroup {
  key: "overview" | "service" | "automation" | "solutions" | "settings";
  titleKey: MessageKey;
  items: SidebarItem[];
}

export const SIDEBAR_GROUPS: SidebarGroup[] = [
  {
    key: "overview",
    titleKey: "nav.group.overview",
    items: [
      { href: "/", labelKey: "nav.dashboard", icon: LayoutDashboardIcon, exact: true },
      { href: "/topology", labelKey: "nav.topology", icon: NetworkIcon },
    ],
  },
  {
    key: "service",
    titleKey: "nav.group.service",
    items: [
      { href: "/channels", labelKey: "nav.channels", icon: RadioIcon },
      { href: "/threads", labelKey: "nav.threads", icon: MessagesSquareIcon },
      { href: "/contacts", labelKey: "nav.contacts", icon: UsersIcon },
    ],
  },
  {
    key: "automation",
    titleKey: "nav.group.automation",
    items: [
      { href: "/agents", labelKey: "nav.agents", icon: BotIcon, minRole: "builder" },
      { href: "/tools", labelKey: "nav.tools", icon: WrenchIcon, minRole: "builder" },
      { href: "/triggers", labelKey: "nav.triggers", icon: ZapIcon, minRole: "builder" },
      { href: "/knowledge-bases", labelKey: "nav.knowledge", icon: DatabaseIcon, minRole: "builder" },
    ],
  },
  {
    key: "solutions",
    titleKey: "nav.group.solutions",
    items: [
      { href: "/architect", labelKey: "nav.architect", icon: SparklesIcon, minRole: "builder" },
      { href: "/templates", labelKey: "nav.templates", icon: FolderGit2Icon, minRole: "builder" },
    ],
  },
  {
    key: "settings",
    titleKey: "nav.group.settings",
    items: [
      { href: "/settings/members", labelKey: "nav.members", icon: UserCogIcon },
    ],
  },
];

export function isRoleAllowed(userRole: WorkspaceRole | null, minRole?: WorkspaceRole): boolean {
  if (!minRole) return true;
  if (!userRole) return false;
  const hierarchy: Record<WorkspaceRole, number> = {
    admin: 4,
    builder: 3,
    operator: 2,
    viewer: 1,
  };
  return hierarchy[userRole] >= hierarchy[minRole];
}

export function getSidebarGroupsForRole(role: WorkspaceRole | null): SidebarGroup[] {
  if (role === "operator") {
    const serviceGroup = SIDEBAR_GROUPS.find((g) => g.key === "service");
    const overviewGroup = SIDEBAR_GROUPS.find((g) => g.key === "overview");
    const automationGroup = SIDEBAR_GROUPS.find((g) => g.key === "automation");
    const solutionsGroup = SIDEBAR_GROUPS.find((g) => g.key === "solutions");
    const settingsGroup = SIDEBAR_GROUPS.find((g) => g.key === "settings");

    const result: SidebarGroup[] = [];
    if (serviceGroup) result.push(serviceGroup);
    if (overviewGroup) result.push(overviewGroup);
    if (automationGroup) result.push(automationGroup);
    if (solutionsGroup) result.push(solutionsGroup);
    if (settingsGroup) result.push(settingsGroup);
    return result;
  }
  return SIDEBAR_GROUPS;
}

/**
 * Determines whether a sidebar navigation item should appear active.
 * - "/" matches only "/"
 * - "/agents" matches "/agents*" as well as "/runs*" since runs are agent executions
 * - other hrefs match when pathname starts with href
 */
export function isRouteActive(href: string, pathname: string): boolean {
  if (href === "/") {
    return pathname === "/";
  }
  if (href === "/agents") {
    return pathname.startsWith("/agents") || pathname.startsWith("/runs");
  }
  return pathname.startsWith(href);
}

