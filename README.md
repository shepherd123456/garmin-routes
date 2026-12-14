# garmin-routes

English · [Česky](README.cs.md)

**A running-loop planner that learns from the runs you actually ran.**

Pick a start point and a distance. The app plans closed running loops on OpenStreetMap data in
three styles (green and quiet, mixed, or as far from home as possible) and exports them as GPX
courses for a Garmin watch. After the run, upload the recording. The app matches it to the map,
finds where you stood at traffic lights, left the plan or slowed down, and asks you a few short
questions. Your answers, stars and marked places then shape the next plans: the planner avoids
long waits and places you did not like, and prefers stretches you enjoyed.

The user interface is in Czech; the code, API and documentation are in English.

![Planning loops from a start point](docs/screenshots/generate.png)
![Loops on the map with their measures](docs/screenshots/results.png)
![A run compared with its plan](docs/screenshots/run.png)

## What it does

- **Loop planning.** Closed loops between a minimum and a maximum distance. Each loop is scored
  on green share, unpaved share, how far it reaches, retraced streets and sharp turns. Options:
  minimum path width, avoiding soft surfaces, smoother routes with fewer turns, and a wish for
  flat or hilly loops.
- **Elevation.** Ascent and descent of every loop from free SRTM elevation tiles. They are
  downloaded once and then cached.
- **GPX for the watch.** GPX 1.1 courses with short ASCII titles. Optional hint waypoints mark
  junctions where you hesitated before and lights where you usually wait.
- **Learning from runs.** Upload a FIT or GPX recording. The app:
  - matches the run to the map with a hidden Markov model;
  - detects stops, skipped stretches, detours and slow stretches;
  - compares the run with the plan.

  Your one-tap answers ("traffic light", "level crossing", "blocked", "unpleasant"), your 1–5 star
  rating of a run and places you mark on its map become edge multipliers and node waiting costs.
  Older knowledge fades with a 90-day half-life. Everything learned can be inspected, switched off
  or deleted item by item.
- **Optional AI review.** Two language models from different providers compare the loops against
  the runner's wishes and write a short Czech verdict. A run debrief suggests what to try next
  time. Code computes every number and every comparison; the models only weigh and write, and any
  drawback the code does not confirm is dropped. Models never see coordinates, addresses or place
  names. This part needs a separate local AI gateway service (see [AI](#ai-optional)).
- **Sharing for an afternoon.** A password-protected public mode with strict limits can be
  exposed through a tunnel. In this mode AI, uploads and learned data are off.

## Technology

| Part | Stack |
| --- | --- |
| Routing | Python 3.12, NetworkX, SciPy sparse Dijkstra on CSR matrices, an edge-based graph for turn penalties, scikit-learn for candidate clustering |
| Map data | OpenStreetMap via Geofabrik extracts tiled once into GeoParquet with `osmium`, or Overpass; GeoPandas and Shapely for green-area overlap |
| Run analysis | FIT/GPX import, `leuvenmapmatching` (HMM) restarted across map gaps, NumPy event detection, SQLite store with schema migrations |
| API | FastAPI, Pydantic v2, server-sent events for job progress |
| Web | React 19, Vite, TanStack Query, MapLibre GL, shadcn/ui on Base UI, Tailwind CSS 4, types generated from OpenAPI |
| Quality | pytest (430+ offline tests, no network and no AI in tests), Vitest, Ruff, oxlint, TypeScript checks, executable acceptance criteria |

## Quick start

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 22+.

```bash
uv sync
cd web && npm ci && npm run build && cd ..
uv run garmin-routes-web          # http://127.0.0.1:8004
```

On Windows, `start.cmd` does all of that in one double-click and opens the browser. It offers
to install a missing uv or Node.js with winget, explains a busy port, and keeps its window open
on an error. `shortcut.cmd` puts a "Garmin trasy" icon on the desktop.

On the first loop in a new country, the app downloads that country's OpenStreetMap extract from
Geofabrik and tiles it once. For the Czech Republic this is about 950 MB and roughly 20 minutes.
Later loops in that country take seconds to a minute or two.

Command-line tools are included as well, for example:

```bash
uv run garmin-loops --start "Horní náměstí, Olomouc" --min-km 8 --max-km 12
```

### Optional CARTO basemap

Besides OpenStreetMap, OpenTopoMap and Esri imagery (no account needed), a light CARTO basemap
appears once you put a free key (non-commercial use, e-mail only, no card, from
https://carto.com/basemaps/apikey/) into `.env` as `GARMIN_ROUTES_CARTO_KEY`. See
[docs/REFERENCE.md](docs/REFERENCE.md#basemaps).

## Tests

```bash
uv run pytest -q                                   # backend, fully offline
uv run ruff check src tests
cd web && npm test && npx tsc -b                   # frontend
uv run python -m garmin_routes.tools.acceptance    # acceptance criteria in docs/ACCEPTANCE.md
```

## AI (optional)

The app never holds API keys and never talks to model providers itself. All language-model calls
go through a separate local gateway, `ai_gate`, on port 8000. That gateway owns the keys, the
model chain, the budget and the free-models-only default. It is a separate project and is not part
of this repository. Without it everything else works the same; the AI cards only say that the
gateway is not answering. To hide them, set `GARMIN_ROUTES_AI_GATE_URL=` (empty) in the
environment or in `.env` (see `.env.example`).

## Project layout

```
src/garmin_routes/
  loops.py, edge_routing.py   loop planner (candidates, scoring, variants, turn penalties)
  extract.py, osm.py          map data: Geofabrik extracts, tiles, Overpass, graph cache
  elevation.py                SRTM tiles, ascent and descent
  learning/                   run import, map matching, events, metrics, store, learned model
  ai/                         gateway client, loop review, run debrief, what the model may see
  api/                        FastAPI app, routers, background workers, public mode
web/src/                      React app (pages: plan, results, routes, upload, run, learned)
docs/ACCEPTANCE.md            acceptance criteria, each tied to a test
docs/REFERENCE.md             detailed usage, options and behaviour
```

## How it was built

Patrik Pastor came up with the idea and the requirements, made the architecture and product
decisions, and reviewed and accepted every stage against real runs. The code was written by AI
coding assistants, stage by stage, each stage with tests and acceptance criteria: the first
stages with [Aider](https://aider.chat) and Gemini (their stage prompts are in `docs/history/prompts/`), the
later ones with [Claude Code](https://claude.com/claude-code).

## Data and licence

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under
the ODbL. Elevation data comes from SRTM via the open Terrain Tiles on AWS.

The code is released under the [MIT licence](LICENSE).
