import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";

import { I18nProvider } from "@/i18n/context";
import { t } from "@/i18n/dictionaries";
import { messages } from "@/i18n/server";
import { LocaleSwitcher } from "@/i18n/switcher";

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

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // Resolved once, here, and handed to both halves of the tree: `lang` on the element, and
  // the provider every client component below reads. Doing it per page would let two screens
  // disagree about the language in the same session — and `<html lang>` is not decoration,
  // it is what a screen reader picks a voice from.
  const { locale, dictionary } = await messages();

  return (
    <html
      lang={locale}
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <I18nProvider value={{ locale, dictionary }}>
          {/* In the layout rather than on each page: the screens are reached from one another
              more often than from a URL, and a run's page — which nothing links to from a
              list — is otherwise a dead end with no way back. */}
          <header className="border-b border-foreground/15">
            <nav className="mx-auto flex w-full max-w-4xl items-center gap-4 px-8 py-3 text-sm">
              {/* Not translated, and not an oversight: it is the product's name. */}
              <Link href="/" className="font-semibold">
                enxame
              </Link>
              <Link href="/tools" className="text-foreground/70 hover:text-foreground">
                {t(dictionary, "nav.tools")}
              </Link>
              <Link href="/agents" className="text-foreground/70 hover:text-foreground">
                {t(dictionary, "nav.agents")}
              </Link>
              <Link href="/triggers" className="text-foreground/70 hover:text-foreground">
                {t(dictionary, "nav.triggers")}
              </Link>
              <Link href="/knowledge-bases" className="text-foreground/70 hover:text-foreground">
                {t(dictionary, "nav.knowledge")}
              </Link>
              <LocaleSwitcher locale={locale} dictionary={dictionary} />
            </nav>
          </header>
          {children}
        </I18nProvider>
      </body>
    </html>
  );
}
