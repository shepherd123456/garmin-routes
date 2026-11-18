{
Use exact paths with forward slashes. Work in parts; finish each part completely (code, tests, README) before starting the next. If you run out of output space, stop after a finished part and name the next part. Everything must be automatic for the user: no manual downloads or conversions. You cannot run commands: the frontend scaffold (Vite, React, TypeScript, Tailwind v4, shadcn/ui) already exists in web/ with all npm packages installed (including zustand). Use the CURRENT stable APIs of the installed versions (check web/package.json), no deprecated APIs. Tailwind v4 has no tailwind.config.js (it uses @import "tailwindcss" and the @tailwindcss/vite plugin).

GOAL: turn the Python package garmin_routes (CLI garmin-loops) into a web app. The core package stays a library with no web imports; the CLI keeps working. New: a FastAPI backend and the React frontend in web/.

PART A - FastAPI backend (src/garmin_routes/api/, console script garmin-routes-web)
1. uv add fastapi[standard] pydantic-settings sse-starlette; dev: httpx, ruff. Settings with pydantic-settings (host 127.0.0.1, port 8000, data dir from platformdirs, dev CORS origin localhost:5173).
2. Endpoints with Pydantic v2 models, tags and operation_ids:
 - GET /api/health
 - POST /api/geocode {query, country?} -> up to 5 candidates {label, lat, lon, country_code}. Reuse NominatimGeocoder (add search(query, limit)). Global lock, 1 request/s, in-memory cache, no autocomplete on keystroke (Nominatim policy).
 - POST /api/jobs {start:{lat,lon,label}, min_km, max_km, steps, profiles[], variants, tolerance, min_reach_ratio, radius_m?} -> 202 {job_id}. Validate: 3<=km<=50, max>=min, steps 1-5, variants 1-3.
 - GET /api/jobs/{id} -> {state: queued|running|done|error, phase, progress 0..1, message, error?}
 - GET /api/jobs/{id}/events -> Server-Sent Events with the same payload (sse-starlette)
 - GET /api/jobs/{id}/routes -> GeoJSON FeatureCollection; each LineString has properties id, profile, length_km, green_pct, unpaved_pct, max_dist_km, overlap_pct, hotspots_used; plus a Point feature for the start.
 - GET /api/routes/{route_id}.gpx and GET /api/jobs/{id}/routes.zip. Server-generated ids only (no path traversal).
 - GET /api/data/status (country tile caches: exist, size, state), POST /api/data/build {country}.
3. Jobs: CPU-heavy work in a ProcessPoolExecutor (max_workers=1, Windows spawn: top-level picklable functions). The worker writes progress to jobs/<id>/status.json under the data dir; the API reads it (SSE polls every 500 ms). Results (GPX + GeoJSON) persist on disk; delete jobs older than 7 days. Add optional progress callbacks to the existing core functions (tile cache build, graph build, per-profile loop search) without changing CLI behaviour. One tile-cache build per country at a time (lock). The first use of a country builds the cache automatically (about 20 minutes, once): say so in the progress message.
4. When web/dist exists serve it with StaticFiles at / and an SPA fallback to index.html. Bind to 127.0.0.1 by default; no auth (local app), document it.
5. Offline tests (pytest + httpx TestClient + fake core functions): validation errors, job lifecycle, GPX download, first SSE event. Ruff config in pyproject.

PART B - frontend foundation in web/ (keep my starter architecture, but with a Zustand store instead of Context)
My starter (create-react-app, JS) had: src/index.js = StrictMode > BrowserRouter > CtxProvider > App; src/App.js = Routes with a Layout route (Outlet) and nested pages; src/hooks/useCtx.js = createContext + provider; src/pages/Layout.js; src/pages/Home.js; Tailwind. Keep this structure, ported to TypeScript, with ONE change: no context provider, global client state lives in a Zustand store.
6. src/main.tsx (StrictMode > QueryClientProvider > BrowserRouter > App), src/App.tsx with Routes. Zustand store in src/stores/ui.ts (current zustand, TypeScript curried create<State>()(...)) with selectedRouteId, visibleProfiles, basemap, theme and their actions. Use the persist middleware (localStorage) only for theme and basemap via partialize, and devtools in development. Components subscribe with selectors (useShallow when selecting several fields), never with a bare useUiStore(). Server data (jobs, routes, geocode results, data status) lives ONLY in TanStack Query and is never copied into the store. Form state stays in react-hook-form, the job id in the URL, ephemeral UI in local useState. Reset selectedRouteId when the job id changes. Add a test that resets the store between tests.
7. ONE FOLDER PER PAGE: src/pages/Layout/index.tsx, src/pages/Generate/index.tsx, src/pages/Results/index.tsx, src/pages/Data/index.tsx. Page-local pieces in src/pages/<Page>/components/ and src/pages/<Page>/hooks/; shared pieces in src/components/ (shadcn is in src/components/ui), src/stores/ and src/lib/. Use react-router (v7) imports.
8. Typed API client: npm script gen:api (openapi-typescript from 127.0.0.1:8000/openapi.json into src/lib/api-types.ts), src/lib/api.ts with openapi-fetch, TanStack Query hooks in src/lib/queries.ts. The Vite proxy /api already exists. Strict TypeScript, ESLint from the template, Prettier, Vitest + Testing Library configured (scripts test, lint, build).
9. Layout page: top bar (app name, links Generate and Data), dark mode (prefers-color-scheme plus a toggle stored in the Zustand store), sonner toasts, responsive.

PART C - pages
10. Generate: react-hook-form + zod. Address search on submit (candidate list from /api/geocode, the chosen start shown as a marker on a small map; clicking the map also sets the start), min/max km (range slider 3-50, default 10-15), steps, profiles (nature, mixed, far), variants, advanced (tolerance, min reach ratio). Submit -> POST /api/jobs -> navigate to /results/:jobId.
11. Results (/results/:jobId): progress card from SSE with phase names and a note when the one-time data build runs; when done: map + table. TanStack Table: sortable columns (profile, length, green %, unpaved %, max distance, overlap, hotspots), profile filter chips (visibleProfiles in the store), row selection (selectedRouteId in the store) highlights the route and fits the bounds, per-row GPX download and a zip button. Job id in the URL so a reload works.
12. Data: status of tile caches (size, built date, state) and a refresh button with confirmation.

PART D - map (MapLibre GL via react-map-gl/maplibre, no API key, no payment)
13. components/MapView: default basemap OpenFreeMap vector style (tiles.openfreemap.org/styles/liberty, check the current docs), switchable OpenTopoMap and Esri World Imagery rasters with correct attribution (basemap in the store). Routes as GeoJSON line layers coloured by profile (nature green, mixed blue, far orange), selected route thicker, start marker, legend, fit to bounds. Hide the provider behind a small interface.
14. OPTIONAL, only if output space remains: Google Maps provider with @vis.gl/react-google-maps, active only when VITE_GOOGLE_MAPS_API_KEY is set (off by default, needs a Google billing account).

PART E - docs
15. README: development (two terminals: uv run garmin-routes-web, and npm run dev in web/), production (npm run build, one process serves everything), regenerating the API types, project structure, state management rules (server state in TanStack Query, client state in Zustand, forms in react-hook-form, URL for the job id), data and cache locations, the first-run build note.

Do not touch the core algorithms. At the end list new dependencies and the exact commands to run.
}