# ATLAS frontend

Next.js (App Router) + TypeScript + Tailwind v4 — hand-scaffolded per
ADR 017 (deterministic, no interactive scaffolder). The UI consumes
only `/api/v1`; no business logic lives here, and every displayed
number comes from a real API response.

## Run

```bash
npm install
npm run dev        # http://localhost:3000 (backend expected on :8000)
npm run build      # production build
npm run typecheck  # tsc --noEmit
```

The backend URL defaults to `http://localhost:8000`; override with
`NEXT_PUBLIC_API_BASE` (CORS on the backend is configured by env —
ADR 014).

## Design system

- `app/tokens.css` — every visual decision as a CSS custom property:
  graphite dark + paper light themes, one electric-teal accent
  reserved for relevance, system font stacks, radii, motion.
- `app/globals.css` — Tailwind v4 `@theme inline` maps the tokens onto
  utilities, so flipping `[data-theme]` re-themes everything at
  runtime. Also: the `glass` utility, the accent focus ring, `<mark>`
  highlight styling and the reduced-motion hammer.
- Theme choice persists in `localStorage`; default follows
  `prefers-color-scheme`.

See `docs/adr/017-frontend-stack.md` for the decisions and their
justification.