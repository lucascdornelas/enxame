import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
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

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        {/* In the layout rather than on each page: the screens are reached from one another
            more often than from a URL, and a run's page — which nothing links to from a
            list — is otherwise a dead end with no way back. */}
        <header className="border-b border-foreground/15">
          <nav className="mx-auto flex w-full max-w-4xl items-center gap-4 px-8 py-3 text-sm">
            <Link href="/" className="font-semibold">
              enxame
            </Link>
            <Link href="/tools" className="text-foreground/70 hover:text-foreground">
              Tools
            </Link>
            <Link href="/agents" className="text-foreground/70 hover:text-foreground">
              Agents
            </Link>
            <Link href="/triggers" className="text-foreground/70 hover:text-foreground">
              Triggers
            </Link>
            <Link href="/knowledge-bases" className="text-foreground/70 hover:text-foreground">
              Knowledge
            </Link>
          </nav>
        </header>
        {children}
      </body>
    </html>
  );
}
