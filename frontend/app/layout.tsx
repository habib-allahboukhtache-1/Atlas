import type { ReactNode } from "react";
import type { Metadata } from "next";
import { CommandPalette } from "@/components/CommandPalette";
import { KeyboardNav } from "@/components/KeyboardNav";
import { ThemeToggle } from "@/components/ThemeToggle";
import "./globals.css";

export const metadata: Metadata = {
  title: "Atlas — lexical search you can see inside",
  description:
    "ATLAS: an independent, from-scratch search engine. Every score, snippet and statistic in this UI comes from the real index.",
};

/**
 * Runs before first paint: restores the persisted theme, else follows
 * the OS preference. Inline (not a module) so there is never a flash
 * of the wrong theme; suppressHydrationWarning on <html> covers the
 * attribute this script sets before React hydrates.
 */
const THEME_INIT = `(function(){try{var t=localStorage.getItem("atlas-theme");if(t!=="light"&&t!=="dark"){t=window.matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";}document.documentElement.dataset.theme=t;}catch(e){document.documentElement.dataset.theme="light";}})();`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT }} />
      </head>
      <body className="min-h-dvh bg-canvas font-sans text-ink antialiased">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:text-ink"
        >
          Skip to content
        </a>
        <header className="flex items-center justify-between px-4 py-3 sm:px-6">
          <a
            href="/"
            className="font-mono text-sm font-semibold tracking-[0.2em] text-ink"
          >
            ATLAS
          </a>
          <ThemeToggle />
        </header>
        <main id="main">{children}</main>
        <KeyboardNav />
        <CommandPalette />
      </body>
    </html>
  );
}