import type { LucideIcon } from "lucide-react";
import {
  BotIcon,
  DatabaseIcon,
  FolderGit2Icon,
  LayoutDashboardIcon,
  MessagesSquareIcon,
  NetworkIcon,
  RadioIcon,
  UsersIcon,
  WrenchIcon,
  ZapIcon,
} from "lucide-react";

import type { MessageKey } from "@/i18n/dictionaries";

export interface SidebarItem {
  href: string;
  labelKey: MessageKey;
  icon: LucideIcon;
  exact?: boolean;
}

export interface SidebarGroup {
  key: "overview" | "service" | "automation" | "solutions";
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
      { href: "/agents", labelKey: "nav.agents", icon: BotIcon },
      { href: "/tools", labelKey: "nav.tools", icon: WrenchIcon },
      { href: "/triggers", labelKey: "nav.triggers", icon: ZapIcon },
      { href: "/knowledge-bases", labelKey: "nav.knowledge", icon: DatabaseIcon },
    ],
  },
  {
    key: "solutions",
    titleKey: "nav.group.solutions",
    items: [
      { href: "/templates", labelKey: "nav.templates", icon: FolderGit2Icon },
    ],
  },
];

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
