# ADR 017: Frontend stack and design system foundation

- Status: accepted (2026-12-19, Phase 6)

## Context

Phase 6 ships the UI skeleton (PLAN § 2.4 A/B/E, § 2.2 identity, § 2.3
keyboard, § 2.6 accessibility): home, results, document page, X-ray.
 Habib's brief fixes Next.js + TypeScript + Tailwind in `/frontend`.

## Decision

- **Next.js (App Router) + TypeScript + Tailwind**, scaffolded by
  hand in `/frontend` (deterministic, no interactive scaffolder).
  Justification: mandated by the brief; App Router gives server
  components + route-based code splitting; Tailwind maps 1:1 onto
  design tokens.
- **System font stacks** (geometric-ish sans via
  `ui-sans-serif/system-ui`, monospace via `ui-monospace`): zero
  network font dependency, honest offline demo. Web fonts are a
  later polish decision (parking lot).
- **Design tokens as CSS custom properties** (`tokens.css`), mapped
  into Tailwind via `@theme`: colors (graphite dark / paper light,
  both first-class), type scale, spacing, radii, motion durations.
  **One accent color (electric teal) used only for relevance**:
  highlights, active score bar, focus ring - color means something
  (PLAN § 2.2). Theme toggle persists in localStorage; default follows
  `prefers-color-scheme`.
- **Motion**: 120 ms fade-and-rise stagger for results; everything
  wrapped in `prefers-reduced-motion` guards (PLAN § 2.6).
- **Playwright** (dev dependency) for e2e: search, filter, X-ray,
  document, typo fix, keyboard navigation. Chromium only for v0.1 CI
  cost control; browsers installed via `npx playwright install`.
- **Dev setup**: `make dev` runs uvicorn (backend) and `next dev`
  (frontend) together; CORS origins by env (ADR 014). Sample-data
  command loads a small committed corpus so a stranger sees results
  immediately (docs/ corpus or fixture-scale sample).
- **Out** (parked, later phases): index constellation, Compare view,
  Search Lab, pipeline theater, admin UI, web fonts, serif reading
  theme.

## Consequences

- `/frontend` is a separate npm workspace; Python CI stays untouched
  by default (Playwright job is separate and optional until the gate).
- The UI consumes only `/api/v1` responses; no business logic in the
  frontend beyond presentation.
- Every displayed number (stats, latency, scores) comes from a real
  API response - no mock data ships in the app.