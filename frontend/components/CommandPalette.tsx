"use client";

/**
 * Command palette (PLAN 2.3): Cmd/Ctrl+K opens a small filterable
 * command list - switch retrieval method, toggle theme, go home,
 * focus search. Every command is a real action on the real app:
 * method switches rebuild the current /search URL (preserving the
 * query and filters, resetting the page), theme toggling clicks
 * the header's actual toggle button.
 *
 * Accessibility: role=dialog with aria-modal, labelled input,
 * listbox/options with aria-activedescendant, Arrow/Enter/Escape
 * handling, backdrop click closes, focus returns to the opener.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { OPEN_PALETTE_EVENT } from "./KeyboardNav";

interface Command {
  id: string;
  label: string;
  hint: string;
  run: () => void;
}

const METHOD_COMMANDS = [
  { value: "bm25", label: "Switch to BM25" },
  { value: "bm25f", label: "Switch to BM25F" },
  { value: "tfidf", label: "Switch to TF-IDF" },
  { value: "boolean", label: "Switch to Boolean" },
] as const;

export function CommandPalette() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    function onOpen() {
      returnFocusRef.current =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      setFilter("");
      setActiveIndex(0);
      setOpen(true);
    }
    window.addEventListener(OPEN_PALETTE_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_PALETTE_EVENT, onOpen);
  }, []);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  function close() {
    setOpen(false);
    returnFocusRef.current?.focus();
  }

  const commands = useMemo<Command[]>(() => {
    if (typeof window === "undefined") return []; // SSR: palette is closed
    const here = new URLSearchParams(window.location.search);
    const onSearch = window.location.pathname === "/search";
    const currentQuery = here.get("q") ?? "";

    function methodCommand(value: string, label: string): Command {
      return {
        id: `method-${value}`,
        label,
        hint: onSearch ? "re-ranks current results" : "runs a search",
        run: () => {
          const params = new URLSearchParams(window.location.search);
          if (!params.has("q")) params.set("q", currentQuery);
          params.set("method", value);
          params.delete("page");
          router.push(`/search?${params.toString()}`);
        },
      };
    }

    return [
      {
        id: "focus-search",
        label: "Focus search",
        hint: "shortcut /",
        run: () => document.getElementById("atlas-search")?.focus(),
      },
      {
        id: "go-home",
        label: "Go to Home",
        hint: "index stats + examples",
        run: () => router.push("/"),
      },
      ...METHOD_COMMANDS.map((method) =>
        methodCommand(method.value, method.label),
      ),
      {
        id: "toggle-theme",
        label: "Toggle light / dark theme",
        hint: "persists locally",
        run: () =>
          document
            .querySelector<HTMLButtonElement>(
              'button[aria-label="Switch between light and dark theme"]',
            )
            ?.click(),
      },
    ];
  }, [open, router]);

  const visible = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    if (!needle) return commands;
    return commands.filter(
      (command) =>
        command.label.toLowerCase().includes(needle) ||
        command.hint.toLowerCase().includes(needle),
    );
  }, [commands, filter]);

  function runCommand(command: Command) {
    close();
    // Defer slightly so focus restoration does not fight navigation.
    window.setTimeout(() => command.run(), 0);
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((current) =>
        visible.length === 0 ? 0 : (current + 1) % visible.length,
      );
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((current) =>
        visible.length === 0
          ? 0
          : (current - 1 + visible.length) % visible.length,
      );
    } else if (event.key === "Enter") {
      event.preventDefault();
      const command = visible[activeIndex];
      if (command) runCommand(command);
    } else if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
  }

  if (!open) return null;

  const listboxId = "atlas-palette-listbox";

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 px-4 pt-24"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        className="glass w-full max-w-md rounded-xl p-2 shadow-lg"
      >
        <label className="sr-only" htmlFor="atlas-palette-input">
          Command palette
        </label>
        <input
          id="atlas-palette-input"
          ref={inputRef}
          type="text"
          role="combobox"
          aria-expanded={true}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-activedescendant={
            visible.length > 0 ? `${listboxId}-opt-${activeIndex}` : undefined
          }
          autoComplete="off"
          value={filter}
          placeholder="Type a command - e.g. tfidf, theme, home"
          onChange={(event) => {
            setFilter(event.target.value);
            setActiveIndex(0);
          }}
          onKeyDown={onKeyDown}
          className="w-full rounded-md bg-transparent px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
        />
        <ul
          id={listboxId}
          role="listbox"
          aria-label="Commands"
          className="mt-1 max-h-72 overflow-auto"
        >
          {visible.map((command, index) => (
            <li
              key={command.id}
              id={`${listboxId}-opt-${index}`}
              role="option"
              aria-selected={index === activeIndex}
            >
              <button
                type="button"
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => runCommand(command)}
                className={
                  index === activeIndex
                    ? "flex w-full items-baseline justify-between gap-3 rounded-md bg-accent-soft px-3 py-2 text-left"
                    : "flex w-full items-baseline justify-between gap-3 rounded-md px-3 py-2 text-left"
                }
              >
                <span className="text-sm text-ink">{command.label}</span>
                <span className="shrink-0 font-mono text-[11px] text-ink-faint">
                  {command.hint}
                </span>
              </button>
            </li>
          ))}
          {visible.length === 0 && (
            <li className="px-3 py-2 text-sm text-ink-faint">
              No matching command.
            </li>
          )}
        </ul>
        <p className="px-3 pb-1 pt-2 font-mono text-[11px] text-ink-faint">
          Arrows + Enter to run, Esc to close
        </p>
      </div>
    </div>
  );
}