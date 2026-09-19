"use client";

import {
  BoxesIcon,
  LockIcon,
  MenuIcon,
  XIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import type { Dictionary } from "@/i18n/dictionaries";
import { t } from "@/i18n/dictionaries";
import type { Locale } from "@/i18n/locale";
import { LocaleSwitcher } from "@/i18n/switcher";
import { cn } from "@/lib/utils";
import { ThemeSwitcher } from "@/theme/switcher";
import type { Theme } from "@/theme/theme";

import { WorkspaceSwitcher } from "@/components/workspace-switcher";
import { useCurrentMember } from "@/lib/use-current-member";
import { getSidebarGroupsForRole, isRoleAllowed, isRouteActive } from "./app-sidebar-nav";

interface AppSidebarProps {
  locale: Locale;
  theme: Theme;
  dictionary: Dictionary;
}

export function AppSidebar({ locale, theme, dictionary }: AppSidebarProps) {
  const pathname = usePathname() || "/";
  const [mobileOpen, setMobileOpen] = useState(false);
  const { role, user } = useCurrentMember();
  const groups = getSidebarGroupsForRole(role);

  const navContent = (onNavigate?: () => void) => (
    <div className="flex h-full flex-col justify-between p-4">
      <div className="space-y-6">
        {/* Brand header */}
        <div className="flex items-center justify-between px-2">
          <Link
            href="/"
            onClick={onNavigate}
            className="flex items-center gap-2.5 font-mono text-base font-semibold tracking-tight lowercase text-foreground transition-opacity hover:opacity-80"
          >
            <div className="flex size-7 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <BoxesIcon className="size-4" />
            </div>
            <span className="font-mono text-base font-semibold tracking-tight">enxame</span>
            <span className="rounded bg-muted px-1.5 py-0.5 text-[0.65rem] font-mono font-normal uppercase text-muted-foreground">
              v3
            </span>
          </Link>

          {/* Close button for mobile drawer */}
          {onNavigate && (
            <Button
              variant="ghost"
              size="icon-sm"
              onClick={onNavigate}
              className="md:hidden"
              aria-label="Close navigation"
            >
              <XIcon className="size-4" />
            </Button>
          )}
        </div>

        {/* Workspace selector */}
        <div className="px-1">
          <WorkspaceSwitcher />
        </div>

        {/* Navigation items grouped by domain */}
        <nav className="space-y-5">
          {groups.map((group) => (
            <div key={group.key} className="space-y-1.5">
              <h3 className="px-2.5 text-[0.68rem] font-semibold uppercase tracking-wider text-muted-foreground/70">
                {t(dictionary, group.titleKey)}
              </h3>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const active = isRouteActive(item.href, pathname);
                  const Icon = item.icon;
                  const isRestricted = !isRoleAllowed(role, item.minRole);

                  if (isRestricted && role === "operator") {
                    return (
                      <div
                        key={item.href}
                        className="flex items-center justify-between gap-2.5 rounded-md px-2.5 py-1.5 text-sm text-muted-foreground/50 cursor-not-allowed select-none"
                        title={t(dictionary, "members.restricted")}
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <Icon className="size-4 shrink-0 text-muted-foreground/40" />
                          <span className="truncate">{t(dictionary, item.labelKey)}</span>
                        </div>
                        <LockIcon className="size-3 shrink-0 text-muted-foreground/40" />
                      </div>
                    );
                  }

                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={onNavigate}
                      className={cn(
                        "flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm transition-colors",
                        active
                          ? "bg-primary/10 text-primary font-medium dark:bg-primary/15"
                          : "text-muted-foreground hover:bg-muted/70 hover:text-foreground",
                      )}
                    >
                      <Icon className={cn("size-4 shrink-0", active ? "text-primary" : "text-muted-foreground")} />
                      <span className="truncate">{t(dictionary, item.labelKey)}</span>
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
      </div>

      {/* Footer controls: user info, theme and language */}
      <div className="mt-auto border-t border-border/50 pt-3 space-y-2">
        {role && (
          <div className="px-2 py-1 flex items-center justify-between gap-2 rounded bg-muted/40 text-xs">
            <span className="truncate font-mono text-[0.7rem] text-muted-foreground">
              {user?.email || "user"}
            </span>
            <span
              className={cn(
                "rounded px-1.5 py-0.2 text-[0.65rem] font-mono font-semibold uppercase tracking-wider shrink-0",
                role === "admin" && "bg-red-500/15 text-red-700 dark:text-red-400",
                role === "builder" && "bg-blue-500/15 text-blue-700 dark:text-blue-400",
                role === "operator" && "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400",
                role === "viewer" && "bg-zinc-500/15 text-zinc-700 dark:text-zinc-400",
              )}
            >
              {role}
            </span>
          </div>
        )}
        <div className="px-2">
          <ThemeSwitcher theme={theme} dictionary={dictionary} />
        </div>
        <div className="px-2">
          <LocaleSwitcher locale={locale} dictionary={dictionary} />
        </div>
      </div>
    </div>
  );

  return (
    <>
      {/* Mobile top bar */}
      <header className="sticky top-0 z-40 flex items-center justify-between border-b border-border/60 bg-background/95 px-4 py-2.5 backdrop-blur md:hidden">
        <Link
          href="/"
          className="flex items-center gap-2 font-mono text-sm font-semibold tracking-tight lowercase text-foreground"
        >
          <div className="flex size-6 items-center justify-center rounded bg-primary/10 text-primary">
            <BoxesIcon className="size-3.5" />
          </div>
          <span>enxame</span>
        </Link>
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => setMobileOpen(true)}
          aria-label={t(dictionary, "nav.toggleSidebar")}
        >
          <MenuIcon className="size-5" />
        </Button>
      </header>

      {/* Mobile drawer overlay */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/40 backdrop-blur-xs transition-opacity animate-in fade-in"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative flex w-72 max-w-[80vw] flex-1 flex-col bg-background shadow-xl duration-200 animate-in slide-in-from-left">
            {navContent(() => setMobileOpen(false))}
          </div>
        </div>
      )}

      {/* Desktop fixed sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-border/60 bg-sidebar text-sidebar-foreground md:flex">
        {navContent()}
      </aside>
    </>
  );
}
