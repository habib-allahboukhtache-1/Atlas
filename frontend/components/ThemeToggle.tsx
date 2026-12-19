"use client";

/**
 * Theme toggle (ADR 017): flips [data-theme] on <html> and persists
 * the choice in localStorage. No React state on purpose - the inline
 * init script in layout.tsx owns the initial value, so there is
 * nothing that could hydrate out of sync. Both icons are rendered and
 * CSS picks one via the `dark` variant, keeping server and client
 * markup identical. Thin 1.5 px strokes, no fill (PLAN 2.2).
 */
export function ThemeToggle() {
  function toggleTheme() {
    const root = document.documentElement;
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try {
      localStorage.setItem("atlas-theme", next);
    } catch {
      // Storage can be unavailable (private mode); the toggle still
      // works for this page view.
    }
  }

  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label="Switch between light and dark theme"
      className="rounded-md p-2 text-ink-muted transition-colors hover:text-ink"
    >
      {/* Sun in dark mode (offers light), moon in light mode. */}
      <svg
        className="hidden dark:block"
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        aria-hidden="true"
      >
        <circle cx="12" cy="12" r="4" />
        <path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
      </svg>
      <svg
        className="dark:hidden"
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79Z" />
      </svg>
    </button>
  );
}