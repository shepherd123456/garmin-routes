# garmin-routes web app

The React front end of garmin-routes (Vite, React 19, TanStack Query, MapLibre GL, shadcn/ui on
Base UI, Tailwind CSS 4). See the [project README](../README.md) for what the app does.

```bash
npm ci
npm run build     # web/dist, served by `uv run garmin-routes-web` on http://127.0.0.1:8004
npm run dev       # Vite dev server; /api is proxied to 127.0.0.1:8004 (vite.config.ts)
npm test          # Vitest
npm run lint      # oxlint
npx tsc -b        # type check
```

`src/lib/api-types.ts` is generated from the server's OpenAPI schema. After changing the API,
start the server and run `npm run gen:api`.

Layout: one folder per page in `src/pages/` (with `components/` and `hooks/` where needed), shared
pieces in `src/components/`, `src/lib/` and `src/stores/`. Server data lives in TanStack Query,
client UI state in a Zustand store (`src/stores/ui.ts`), forms in react-hook-form.
