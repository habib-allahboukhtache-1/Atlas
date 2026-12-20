"use client";

/**
 * The search field (PLAN 2.4 A): a native GET form to /search, so
 * submission works with zero JavaScript, plus an autocomplete
 * dropdown fed by the real /api/v1/autocomplete endpoint.
 *
 * Accessibility (PLAN 2.6): the WAI-ARIA combobox pattern - input is
 * role=combobox with aria-expanded/aria-activedescendant, the list is
 * a listbox of options; ArrowUp/Down move, Enter selects, Escape
 * closes. Autocomplete failures (backend down, abort) never block
 * searching: the form still submits whatever was typed.
 */

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { getAutocomplete, type AutocompleteItem } from "@/lib/api";

interface SearchFieldProps {
  initialValue?: string;
  autoFocus?: boolean;
  large?: boolean;
  placeholder?: string;
}

export function SearchField({
  initialValue = "",
  autoFocus = false,
  large = false,
  placeholder = "Search the index...",
}: SearchFieldProps) {
  const router = useRouter();
  const [value, setValue] = useState(initialValue);
  const [items, setItems] = useState<AutocompleteItem[]>([]);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const rootRef = useRef<HTMLDivElement>(null);
  const listboxId = useId();
  // The dropdown must never open on mount (e.g. arriving on /search
  // with an initial value): only after the user actually types.
  const userEditedRef = useRef(false);

  // Fetch completions for the current prefix. Every effect run aborts
  // the previous request, and a `stale` flag makes late responses
  // impossible to render - the dropdown can never show results for a
  // prefix the user has already typed past.
  useEffect(() => {
    if (!userEditedRef.current) return;
    const trimmed = value.trim();
    if (trimmed.length === 0) {
      setItems([]);
      setOpen(false);
      return;
    }
    const controller = new AbortController();
    let stale = false;
    getAutocomplete(trimmed, 10, controller.signal)
      .then((response) => {
        if (stale) return;
        setItems(response.items);
        setOpen(response.items.length > 0);
        setActiveIndex(-1);
      })
      .catch(() => {
        // Aborted, or the backend is down: autocomplete is a courtesy,
        // never a gate. Searching still works.
        if (!stale) {
          setItems([]);
          setOpen(false);
        }
      });
    return () => {
      stale = true;
      controller.abort();
    };
  }, [value]);

  // Click/tap outside closes the dropdown.
  useEffect(() => {
    function onPointerDown(event: MouseEvent | TouchEvent) {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
        setActiveIndex(-1);
      }
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("touchstart", onPointerDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("touchstart", onPointerDown);
    };
  }, []);

  function selectItem(item: AutocompleteItem) {
    setValue(item.text);
    setOpen(false);
    setActiveIndex(-1);
    router.push(`/search?q=${encodeURIComponent(item.text)}`);
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" && open && items.length > 0) {
      event.preventDefault();
      setActiveIndex((current) => (current + 1) % items.length);
    } else if (event.key === "ArrowUp" && open && items.length > 0) {
      event.preventDefault();
      setActiveIndex((current) => (current - 1 + items.length) % items.length);
    } else if (event.key === "Enter" && open && activeIndex >= 0) {
      // Selecting a completion must not also submit the form.
      event.preventDefault();
      const item = items[activeIndex];
      if (item) selectItem(item);
    } else if (event.key === "Escape") {
      setOpen(false);
      setActiveIndex(-1);
    }
  }

  return (
    <div ref={rootRef} className="relative w-full">
      <form action="/search" method="get" role="search">
        <label className="sr-only" htmlFor="atlas-search">
          Search query
        </label>
        <input
          id="atlas-search"
          name="q"
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          aria-activedescendant={
            open && activeIndex >= 0 ? `${listboxId}-opt-${activeIndex}` : undefined
          }
          aria-keyshortcuts="/"
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="off"
          spellCheck={false}
          autoFocus={autoFocus}
          value={value}
          onChange={(event) => {
            userEditedRef.current = true;
            setValue(event.target.value);
          }}
          onKeyDown={onKeyDown}
          onBlur={() => setOpen(false)}
          placeholder={placeholder}
          className={
            large
              ? "glass w-full rounded-xl px-5 py-3.5 font-mono text-base text-ink shadow-sm placeholder:text-ink-faint sm:text-lg"
              : "glass w-full rounded-md px-3 py-2 font-mono text-sm text-ink placeholder:text-ink-faint"
          }
        />
      </form>

      {open && items.length > 0 && (
        <ul
          id={listboxId}
          role="listbox"
          aria-label="Search suggestions"
          className="glass absolute z-40 mt-2 max-h-72 w-full overflow-auto rounded-lg p-1"
        >
          {items.map((item, index) => (
            <li
              key={`${item.source}:${item.text}`}
              id={`${listboxId}-opt-${index}`}
              role="option"
              aria-selected={index === activeIndex}
            >
              <button
                type="button"
                // mousedown, not click: beats the input's blur so the
                // selection lands before the dropdown closes.
                onMouseDown={(event) => {
                  event.preventDefault();
                  selectItem(item);
                }}
                onMouseEnter={() => setActiveIndex(index)}
                className={
                  index === activeIndex
                    ? "flex w-full items-baseline justify-between gap-3 rounded-md bg-accent-soft px-3 py-1.5 text-left"
                    : "flex w-full items-baseline justify-between gap-3 rounded-md px-3 py-1.5 text-left"
                }
              >
                <span className="truncate font-mono text-sm text-ink">
                  {item.text}
                </span>
                <span className="shrink-0 text-[10px] uppercase tracking-wider text-ink-faint">
                  {item.source === "queries" ? "past search" : "vocabulary"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}