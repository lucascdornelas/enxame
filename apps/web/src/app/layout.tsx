import type { Metadata } from "next";
import localFont from "next/font/local";

import { AppSidebar } from "@/components/app-sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { I18nProvider } from "@/i18n/context";
import { messages } from "@/i18n/server";
import { currentTheme } from "@/theme/server";
import { themeClass } from "@/theme/theme";

import "./globals.css";

/**
 * The two typefaces, from files in this repository rather than from Google.
 *
 * `next/font/google` downloads the font at *build* time, which made `docker compose build`
 * depend on reaching `fonts.googleapis.com` from inside the build container — and the image
 * then failed to build on any machine whose container traffic is proxied, offline, or behind
 * TLS interception. It also quietly contradicted the README's first claim: that the only
 * thing leaving the machine is the call to the model provider.
 *
 * Both are variable fonts covering 100–900 in one file, and only the `latin` subset is
 * vendored — the same subset the Google loader was asked for. Shipping the other four would
 * put fonts nobody renders into the image.
 */
const geistSans = localFont({
  src: "./fonts/Geist-latin.woff2",
  variable: "--font-geist-sans",
  weight: "100 900",
  display: "swap",
});

const geistMono = localFont({
  src: "./fonts/GeistMono-latin.woff2",
  variable: "--font-geist-mono",
  weight: "100 900",
  display: "swap",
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
  const [{ locale, dictionary }, theme] = await Promise.all([messages(), currentTheme()]);

  return (
    <html
      lang={locale}
      // The palette class is written here, by the server, which is what makes the choice
      // arrive with the first paint instead of after it. `system` contributes nothing and the
      // media query in `globals.css` answers instead — see `theme.ts`.
      className={`${geistSans.variable} ${geistMono.variable} ${themeClass(theme)} h-full antialiased`}
    >
      <body className="min-h-full bg-background text-foreground">
        <I18nProvider value={{ locale, dictionary }}>
          {/* Every tooltip in the app needs an ancestor provider — shadcn's `Tooltip` does not
              bring its own — and the only ancestor every screen shares is this one. */}
          <TooltipProvider>
            <AppSidebar locale={locale} theme={theme} dictionary={dictionary} />
            <div className="flex min-h-screen flex-col md:pl-64">
              <div className="flex-1">
                {children}
              </div>
            </div>
          </TooltipProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
