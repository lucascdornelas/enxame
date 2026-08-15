import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";

import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { I18nProvider } from "@/i18n/context";
import { type MessageKey, t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { LocaleSwitcher } from "@/i18n/switcher";
import { currentTheme } from "@/theme/server";
import { ThemeSwitcher } from "@/theme/switcher";
import { themeClass } from "@/theme/theme";

import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "enxame",
  description: "Operational automation with AI agents",
};

/** The four screens an operator moves between, in the order the work happens in. */
const SECTIONS: { href: string; label: MessageKey }[] = [
  { href: "/tools", label: "nav.tools" },
  { href: "/agents", label: "nav.agents" },
  { href: "/triggers", label: "nav.triggers" },
  { href: "/knowledge-bases", label: "nav.knowledge" },
];

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // Resolved once, here, and handed to both halves of the tree: `lang` on the element, and
  // the provider every client component below reads. Doing it per page would let two screens
  // disagree about the language in the same session — and `<html lang>` is not decoration,
  // it is what a screen reader picks a voice from.
  const [{ locale, dictionary }, theme] = await Promise.all([messages(), currentTheme()]);

  return (
    <html
      lang={locale}
      // The palette class is written here, by the server, which is what makes the choice
      // arrive with the first paint instead of after it. `system` contributes nothing and the
      // media query in `globals.css` answers instead — see `theme.ts`.
      className={`${geistSans.variable} ${geistMono.variable} ${themeClass(theme)} h-full antialiased`}
    >
      <body className="flex min-h-full flex-col">
        <I18nProvider value={{ locale, dictionary }}>
          {/* Every tooltip in the app needs an ancestor provider — shadcn's `Tooltip` does not
              bring its own — and the only ancestor every screen shares is this one. */}
          <TooltipProvider>
            {/* In the layout rather than on each page: the screens are reached from one another
                more often than from a URL, and a run's page — which nothing links to from a
                list — is otherwise a dead end with no way back.
                Sticky, because the run timeline is the one screen that grows without bound and
                scrolling to the bottom of it should not cost the way out. */}
            <header className="sticky top-0 z-40 border-b bg-background/90 backdrop-blur">
              <nav className="mx-auto flex w-full max-w-5xl items-center gap-5 px-6 py-3 text-sm">
                {/* Not translated, and not an oversight: it is the product's name. Set in the
                    mono face, which is the one typographic joke this interface makes — the
                    thing being operated is a process, and its name reads like one. */}
                <Link
                  href="/"
                  className="font-mono text-[0.95rem] font-medium tracking-tight lowercase"
                >
                  enxame
                </Link>
                {SECTIONS.map((section) => (
                  <Link
                    key={section.href}
                    href={section.href}
                    className="text-muted-foreground transition-colors hover:text-foreground"
                  >
                    {t(dictionary, section.label)}
                  </Link>
                ))}
                {/* Both preferences in one group, pushed right together. The `ml-auto` moved
                    here from the locale switcher when the theme joined it: two controls each
                    claiming the free space would have put one of them in the middle of the
                    navigation. */}
                <div className="ml-auto flex items-center gap-4">
                  <ThemeSwitcher theme={theme} dictionary={dictionary} />
                  <LocaleSwitcher locale={locale} dictionary={dictionary} />
                </div>
              </nav>
            </header>
            {children}
            {/* The palette as a prop rather than from a client-side theme store: the server
                already knows it, and a second source for the same fact is how the two come to
                disagree for one paint. See `components/ui/sonner.tsx`. */}
            <Toaster theme={theme} position="bottom-right" />
          </TooltipProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
