"use client";

/**
 * Global keyboard shortcuts (PLAN 2.3), mounted once in the root
 * layout:
 *
 *   /            focus the search field, from anywhere
 *   j / k        move through result cards (focus follows)
 *   Enter        open the focused result
 *   x            toggle the focused result's X-ray
 *   Esc          back out (clear the selection)
 *   Cmd/Ctrl+K   open the command palette (see CommandPalette)
 *
 * Typing in any field is never hijacked: shortcuts only fire when
 * the event target is not an input/textarea/select/contentEditable.
 * Result navigation targets the cards' title links, so the accent
 * :focus-visible ring (globals.css) always shows where you are.
 */

import { useEffect, useRef } from "react";

export const OPEN_PALETTE_EVENT = "atlas:open-palette";

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.tagName === "INPUT" ||
    target.tagName === "TEXTAREA" ||
    target.tagName === "SELECT" ||
    target.isContentEditable
  );
}

export function KeyboardNav() {
  const selectedRef = useRef(-1);

  useEffect(() => {
    function cards(): HTMLElement[] {
      return [
        ...document.querySelectorAll<HTMLElement>("[data-result-index]"),
      ];
    }

    function focusCard(index: number): boolean {
      const card = cards()[index];
      if (!card) return false;
      selectedRef.current = index;
      const titleLink = card.querySelector<HTMLElement>("h2 a");
      (titleLink ?? card).focus();
      return true;
    }

    function focusedIndex(): number {
      const active = document.activeElement;
      if (active instanceof HTMLElement) {
        const card = active.closest<HTMLElement>("[data-result-index]");
        if (card) return Number(card.dataset.resultIndex ?? -1);
      }
      return selectedRef.current;
    }

    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        window.dispatchEvent(new Event(OPEN_PALETTE_EVENT));
        return;
      }
      if (isEditableTarget(event.target)) return;

      if (event.key === "/") {
        event.preventDefault();
        document.getElementById("atlas-search")?.focus();
        return;
      }

      const list = cards();
      if (list.length === 0) return;

      if (event.key === "j" || event.key === "k") {
        event.preventDefault();
        const current = focusedIndex();
        const next =
          event.key === "j"
            ? Math.min(current + 1, list.length - 1)
            : Math.max(current - 1, 0);
        focusCard(next === -1 ? 0 : next);
      } else if (event.key === "x") {
        const index = focusedIndex();
        if (index < 0) return;
        const button = list[index]?.querySelector<HTMLButtonElement>(
          'button[aria-controls^="xray-"]',
        );
        button?.click();
      } else if (event.key === "Enter") {
        const index = focusedIndex();
        if (index < 0) return;
        // A focused link/button activates natively; only synthesize
        // the click when focus is on the page body.
        if (document.activeElement === document.body) {
          event.preventDefault();
          list[index]?.querySelector<HTMLElement>("h2 a")?.click();
        }
      } else if (event.key === "Escape") {
        selectedRef.current = -1;
        if (document.activeElement instanceof HTMLElement) {
          document.activeElement.blur();
        }
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  return null;
}