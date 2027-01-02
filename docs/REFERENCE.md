# Reference

Detailed usage of the command-line tools and the web app. For an overview see the
[README](../README.md).

## Command line: `garmin-loops`

Generate closed running loops from any address or `"lat, lon"`:

```bash
uv run garmin-loops --start "Horní náměstí, Olomouc" --min-km 10 --max-km 15 --steps 3 --out-dir routes
uv run garmin-loops --start "49.5938, 17.2509" --source extract --osm-file ./region.osm.pbf
uv run garmin-loops-show            # serves routes/index.html on 127.0.0.1 and opens it
```

The map is served over `http://127.0.0.1` rather than opened as `file://`. Without an HTTP
`Referer`, the OpenStreetMap tile servers refuse tile requests.

Options:

- `--start`: start address or `"lat, lon"` (required).
- `--min-km` / `--max-km`: loop length range (default `10` / `15`).
- `--steps`: evenly spaced target lengths between min and max (default `3`).
- `--profiles`: any of `nature,mixed,far`.
  - `nature` strongly prefers parks, forests, meadows, trails and unpaved surfaces and avoids busy
    roads.
  - `mixed` balances green and ordinary quiet streets.
  - `far` reaches as far from the start as possible on quiet roads.
- `--variants`: alternatives per profile and length (default `2`; any two share less than 60 % of
  their edges).
- `--tolerance`: allowed relative length deviation (default `0.07`).
- `--min-reach-ratio`: reject `nature`/`mixed` loops that stay too close to the start
  (default `0.12`).
- `--straightness 0..3`: turn penalties for smoother loops.
- `--min-width`: minimum path width.
- `--avoid-soft-surfaces`: avoid soft surfaces.
- `--no-learning`: ignore what earlier runs taught the planner.
- `--hints` / `--no-hints`: hint waypoints in the GPX (see below).
- `--radius`, `--country`, `--source auto|overpass|extract`, `--osm-file`, `--region`,
  `--refresh-data`, `-v`.

`garmin-routes` builds a route through explicit waypoints, for example:

```bash
uv run garmin-routes --start "Horní náměstí, Olomouc" -w "49.5925,17.2661" -o route.gpx
```

### Hint waypoints

With hints on (the default), the GPX gets a few named waypoints where earlier runs showed
trouble:

- at a junction where you were unsure of the way: `Vlevo`, `Vpravo` or `Rovne` (left, right,
  straight on);
- at a spot where you learned to wait at least 15 s: `Semafor ~25 s` (`Prejezd ~30 s` at a level
  crossing).

Names are ASCII and shorter than 20 characters, because watches draw longer names badly. Garmin
Connect may drop or convert waypoints when it imports a GPX course. Copying the file over USB into
the watch's `GARMIN/NewFiles` folder keeps them.

### Map data

- The first loop in a country downloads its Geofabrik extract once and tiles it into 0.25°
  GeoParquet tiles under the user data directory. Later runs load only the tiles they need.
- The extract is deleted once its tiles are complete; `tiles/<country>/manifest.json` keeps its
  date, size and SHA-256. Download, build and deletion run under the country's build lock, in
  `garmin-loops` too: it waits for a build of the server and takes its tiles. A file given with `--osm-file` or copied in by hand is never deleted.
  Refreshing a country downloads the extract again.
- Approximate extract sizes: `cz` ~950 MB, `sk` ~240 MB, `pl` ~1.9 GB, `at` ~730 MB, `de` ~4.4 GB.
- Overpass endpoints can be overridden with `GARMIN_ROUTES_OVERPASS_ENDPOINTS` (comma-separated).

### What a loop may use

The tiles keep the raw tags and outlines; the decisions are made when the graph is loaded, by
the table in `rules.py` (`RULES_VERSION`), so a changed rule needs no rebuild of the tiles.
`graph_build.py` applies the rules, `route_check.py` judges a finished loop on its own and a
loop that breaks a hard rule is never handed out. What is certain is removed; what is only
likely unwelcome stays and costs four times as much (`restricted`).

- **Access.** Ways with `foot=no|private` or `fee=yes` (also when `foot` or `access` lets
  walkers in: they let in who pays), or with `access=no|private|permit|military|emergency`
  without an explicit permission for walkers, are left out; `access=customers|delivery` is
  restricted. Nobody runs on a via ferrata, inside a building (`corridor`), in a lift, on an
  escape lane, an emergency bay, the outline of a rest or service area, or on a path of the two
  hardest `sac_scale` grades (`demanding_alpine_hiking`, `difficult_alpine_hiking`), whatever
  `foot` says; a `busway` only when `foot` allows it. A barrier cuts the way through it when it is locked, closed to walkers, paid or
  a private gate; lift gates and bollards stop cars only.
- **Closed areas.** Zoos, theme parks, aquariums, water parks and military areas, and schools,
  gardens, industrial sites and the like with paid or private entry, are left out: an edge with
  more than half of its length inside (the outline shrunk by 5 m), or with a stretch of more
  than 100 m inside however long it is, is dropped (when only neighbours on one way have such a
  stretch together, the one with most of it), unless the way
  itself is open to walkers or is a public street. Loops run around them. Cemeteries, botanical
  gardens and customers-only areas are restricted. Forests, protected areas, housing estates,
  camp sites, car parks and buildings never count: their `access` is meant for vehicles.
- **Rings and parallel streets.** Two nodes of the graph are joined by one edge at most and no
  edge returns to its own node, because the planner, the checker and the run matcher know an
  edge by its two nodes. A ring with a single junction is split at two of its inner nodes; of
  several streets between the same two junctions the shortest keeps the pair and every other
  one is split at an inner node (a real OSM node, so its id is stable), or, when it is straight,
  at a midpoint with an id made from the way (below -2^48; copies for levels lie above it).
  Areas judge the whole street before the split, the parts inherit the result. The nodes of the
  splits carry `split`, so the checker puts the parts together before it judges them.
- **Levels.** Ways join only at shared OSM nodes. A bridge or a tunnel (level = `layer`, else 1
  or -1, also with `layer=0`) joins other ways at its ends. In its middle, also when it is drawn
  in several pieces that continue each other, a way on another level gets its own copy of the
  node, so a loop never jumps between the levels. Pieces continue each other when they leave the
  node at least 120° apart, or 90° when they are the same road (`highway` and `name`) and another
  way (also one closed to walkers) runs through between them; a piece closed to walkers counts,
  and so do two bridges (or two tunnels) of different levels. Where structures on several levels
  share a node, one that walkers use decides. `graph.graph["mid_structures"]` keeps those nodes for the
  checker. Steps join anywhere; boardwalks, building passages
  and culverts are ground level.
- **Motor roads.** Loops never run along a motorway, a trunk road or their slip roads, nor
  along another road with `motorroad=yes` (crossing it is fine; tiles built before rules
  version 4 do not hold that tag, there the rule starts with their next rebuild). A way
  is cut where a motorway runs through its node on the same level; a motorway slip road may be
  crossed at a marked crossing or signals within 40 m; trunk roads are crossed anywhere (the
  owner's decision). Footbridges and underpasses stay. The stretch of an ordinary street
  between two junctions that touches the mouth of a motorway slip road is restricted.
- **State borders.** `borders.py` asks Overpass once per start and radius where the state
  borders (`admin_level=2`) and the crossing points (`barrier=border_control`) are, and caches
  the answer beside the maps, also when it is "no border here", for 30 days. A border between two Schengen
  states may be crossed anywhere. Any other border, or one with an unknown side, may be crossed
  only where the line is met within 50 m of a crossing point tagged as open to walkers (`foot`;
  an untagged one counts as closed). When the borders cannot be found out, a job goes on only in
  a country without an external land border (`rules.INNER_STATES`) and only when the start also
  lies in that country's rough box (`rules.INNER_STATE_BOXES`; the web sends the country of the
  search filter, also for a start clicked elsewhere), otherwise it fails. All other
  ways over it are removed for every profile, and the checker (`border_crossing`) judges the
  finished loop again. Opening hours and travel documents are not checked. When a border within
  the radius can be crossed, the map comes from Overpass, because a country's tiles end at its
  border. `garmin-loops`
  first puts the tiles of all the countries there together (`borders.load_map`) and asks Overpass
  only when one of them is not ready; the analysis of a run takes the tiles of every ready country
  the run touches. `far` then offers a loop over the border for every length for which one passes the
  other rules (`crosses_border` = the neighbour's ISO code, `?` when unknown), preferably on a
  paved way. A place is abroad by the borders on the straight line to it from the start, and only
  when it is more than 15 m behind the line (`ABROAD_MIN_M`): a path that weaves along a border is
  at home. When there is no such loop, `warnings` in `routes.geojson` says why. If the borders cannot
  be found out, the job goes on with a warning. `GARMIN_ROUTES_BORDERS=0` switches all this off.
- **Start.** The start must be within 300 m of a street, measured to the street itself. Loops are
  planned in the connected part of the map the start is at, for every length in the nearest one
  that has enough streets for it; a part counts as behind a border only when all its junctions
  are. Loops start at a junction: when it is over 100 m from the chosen start, `warnings` says so.
  `garmin-routes` never moves its start or places over an external border, leaves out places
  without a permitted way there and back, and refuses a route that breaks a hard rule.
- **Small loops.** A small loop is a stretch after which the track comes back within 25 m of
  itself on the same level: always when shorter than 1 km, up to a quarter of the loop when it
  is thin (there and back along the same street or its other pavement). Coming near counts after
  150 m; a shorter lap, from 50 m, counts when it ends at the very junction where it began
  (also back over steps or a ramp, not the same place under a bridge). A bigger round lap
  around something stays; `far` loops keep their out-and-back. The planner puts via points
  only where a loop can pass through (never into a dead end), makes later legs pay for running
  alongside earlier ones, and cuts out spurs there and back. Each small loop left costs score;
  loops with any are offered only when there are not enough without, and say how many
  (`small_loops`). A round small loop around a pond or lake (water covers at least 30 % of what
  it encloses; `graph.graph["water_areas"]`, rivers excluded) is no small loop: the runner
  recognises it.
- **Marked trails.** Ways of `route=hiking|foot` relations (the KČT trails in Czechia) carry
  `marked_trail=yes` and cost 20 % less in `nature`, 10 % less in `mixed`
  (`config.MARKED_TRAIL_COST_FACTOR`).
- Every rule names its source (OSM Wiki, Act 361/2000 Coll., the owner's requirement) or is
  marked as our own judgement: `rule_sources.py`, table in `docs/RULE_SOURCES.md`.
- These rules apply to the local extract and its tiles (format v7 with marked trails and
  ponds; an older tile cache is rebuilt once, about 20 minutes for `cz`) and to the Overpass
  fallback: it downloads raw OSM data around the start (`osm.overpass_map_query`: highways,
  closed, green and water areas, trail relations, every node with its barrier tags) and reads
  it with the same `OsmExtractReader`. Its GraphML cache carries the rules version and
  `_overpass` in its name and keeps the closed and water areas and motor-road nodes for the
  checker. It never stands in for a country map that is ready. Cached tile graphs carry the
  country in their key, because two countries share the tiles at their border; files named before
  that are still used.

## Web app

```bash
uv run garmin-routes-web     # 127.0.0.1:8004, serves web/dist when it exists
```

On Windows, `start.cmd` prepares the environment and builds the web app on its first run. It
starts the AI gateway from `..\ai_gate` if that is present and not running, then starts the
server and opens the browser. `start.ps1` accepts `-NoAi`, `-NoBrowser` and `-Shortcut` (only
creates the desktop shortcut "Garmin trasy"; `shortcut.cmd` runs that). A missing uv or Node.js
is offered for installation with winget; a port used by another program stops the start with an
explanation of `GARMIN_ROUTES_PORT`.

The server binds to `127.0.0.1` and has no authentication. It is a single-user local app; see
"Public mode" below for sharing.

### Basemaps

The map switcher offers OpenStreetMap, OpenTopoMap and Esri imagery, none of them needs an account.
A fourth, lighter basemap from CARTO (Voyager) appears once you add a key:

1. Open https://carto.com/basemaps/apikey/, enter your e-mail address and request a key. It is free
   for non-commercial use (up to 5 million tiles a month), needs no account and no card.
2. Copy the key from the e-mail into `.env` in the project folder:
   `GARMIN_ROUTES_CARTO_KEY=<your key>` (`.env` is not committed).
3. Restart the app; the switcher shows "Světlá".

The key reaches only your own browser through `/api/health`; public mode never hands it out. Above
the free limit CARTO blocks tiles, it does not bill. Attribution "© OpenStreetMap contributors,
© CARTO" is shown on the map.

### Elevation and terrain

Every loop gets ascent and descent from SRTM tiles. Each tile covers 1° × 1° and is about 9 MB,
from the open Terrain Tiles on AWS, with no key. The values show in the table, on the
selected-loop bar and in the AI review. Without internet a loop simply has no elevation. Switch
the download off with `GARMIN_ROUTES_ELEVATION=0`.

The **Kopce** (hills) choice in the form re-ranks the candidates of every profile and length by
climbing per kilometre before the variants are picked:

- the options are "don't mind", "rather flat" and "rather hilly";
- each m/km of climbing moves the score by 0.03, counted up to 40 m/km;
- without elevation data the wish is skipped and the progress message says so.

### Runs: answers, stars, marks and re-analysis

- **Questions after upload.** The app asks about the most important places of the run. One tap
  answers each: "traffic light or crossing", "level crossing", "just stopped", "blocked",
  "unpleasant", "unsure of the way". "Only this time" makes an answer count for less.
- **Stars (1–5)** on the run page.
  - Edges of a 4–5 star run are preferred slightly, edges of a 1–2 star run avoided slightly.
  - Stars carry at most 30 % of the weight of a confirmed answer, and their effect fades over time.
  - Stars never override an answer about a place and never close an edge.
- **Marking a place.** Choose "liked it here" or "unpleasant place" and click your track on the
  run map, within 40 m of it.
  - The mark snaps to the edge you ran along. The planner treats it as a confirmed answer about
    that edge.
  - Runs analysed before marks existed must be re-analysed once first.
- **Re-analyse** analyses the run again, for example after an app update.
  - Answers move to the same places.
  - An answer about a place (a level crossing, a confusing junction) stays even when the stop
    disappears.
  - When the plan's job has been deleted, the plan stored with the run is used.

### AI review (optional)

Language models are reached only through the local AI gateway (`ai_gate`, port 8000), which holds
the keys, the model chain, the spending and the paid-model cap. garmin-routes has no keys of its
own.

- **Loop review.** Two models from different providers compare the loops in one gateway batch.
  - Each loop gets a 1–10 score (the mean of both opinions), one sentence, pros and cons, and one
    loop is recommended.
  - Code computes the comparisons with the wishes: length in range, overlap, turns, width,
    surface, waits and terrain. A con that these checks do not confirm is dropped.
  - "A more thorough opinion" asks only the gateway's strongest models (`quality: "best"`,
    120 s deadline).
- **Run debrief.** How the run compared with the plan, what cost time, and what to try next time.
- **Note suggestion.** The runner's own words about a place become a suggested answer. Nothing is
  saved until confirmed.

What the models receive:

- Loop review: loop measures, the wishes from the form, and the runner's recent star ratings
  (profile, length, pace, number of stops).
- Run debrief: numbers, event kinds, the minute of the run and the kind of place from the map.
- Note suggestion: the note text, the event kind, the length of the stop and the surroundings from
  the map.

They never receive coordinates, the start address, place names or file names. AI is always off in
public mode.

Settings (environment or `.env`, see `.env.example`):

- `GARMIN_ROUTES_AI_GATE_URL`: gateway URL. The default is `http://127.0.0.1:8000`; empty switches
  AI off. A gateway on another machine also needs `GARMIN_ROUTES_AI_GATE_TOKEN`.
- `GARMIN_ROUTES_AI_ALLOW_PAID=1`: allows paid models; free models only otherwise.
- `GARMIN_ROUTES_AI_NOTES_LOCAL=1`: notes are read only by a model on this machine.

Spending: shown under the loop review, or `uv run garmin-tools ai`.

### Public mode through a tunnel

The server keeps listening on `127.0.0.1` and a tunnel exposes it. Public mode refuses to start
without a password.

```powershell
$env:GARMIN_PUBLIC = "1"
$env:GARMIN_PUBLIC_PASSWORD = "a-long-password"   # at least 8 characters, required
$env:GARMIN_PUBLIC_USER = "runner"                # optional
uv run garmin-routes-web
cloudflared tunnel --url http://127.0.0.1:8004    # in a second window
```

What public mode changes:

- **Login.** Every request needs HTTP Basic authentication; only `/api/health` stays open. After
  10 failed attempts within a minute from one address, the server answers 429 for a while.
- **Queue.** One loop job runs at a time and at most three wait.
- **Limits.** At most 20 km, 3 length steps, 2 variants and a 12 km map radius. Address search
  is rate-limited.
- **Map data.** The start must lie in a country whose map data is already built; nothing is
  downloaded.
- **Turned off.** Uploads, learned data, route status changes and data builds are off. Loops are
  planned without learned data or hints.
- **Errors and headers.** Error messages are generic. Responses carry security headers, and
  `/docs` is hidden.

## Maintenance

```bash
uv run garmin-tools clean --dry-run   # app-specific: --outputs (generated routes), --data (map data)
uv run devtool clean                  # caches and build leftovers (shared tool)
uv run devtool zip                    # a clean source archive (shared tool)
uv run garmin-tools ai                # AI status and spending
```

To move the project to another computer, `uv run devtool zip` writes one zip to
`.devlog/outbox`: the source as git keeps it, `uv.lock`, `web/package-lock.json`
and `OBNOVA.md` (the steps to restore it). `--history` adds the whole git history as a bundle,
`--check` unpacks the zip into a temporary folder, runs `uv sync` and the tests there and deletes it.
The zip never carries `.env`, run records (`.fit`, `.gpx`), learned data, map caches, logs or
outputs (the `private` list in `[tool.devtool]` in `pyproject.toml`); your runs and learned data
live outside the project in the app's data folder. `devtool` is the developer tool the projects on
this computer share (a library maintained by product_search, tag in `pyproject.toml`).
