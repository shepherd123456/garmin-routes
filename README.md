# garmin-routes

GPX route generator for Garmin devices (such as Garmin fenix 6 Pro) built on OpenStreetMap data, OSMnx, NetworkX, and SciPy.

## Features

- **`garmin-routes`**: builds closed-loop routes visiting explicit waypoints or presets.
- **`garmin-loops`**: generates closed running loops of configurable target distances from any start address across three profiles (`nature`, `mixed`, `far`), with automatic caching, one-time country tiling, and an interactive Folium map.
- **`garmin-loops-show`**: serves the generated map directory over `http://127.0.0.1` on a free port and opens it in your default browser.
- Downloads walkable street and path networks via OSMnx (`network_type="walk"`) with tenacity retries and Overpass endpoint fallback, or indexes local `.osm.pbf` / `.osm` extracts once into `0.25°` Parquet/GeoParquet tiles via `osmium.FileProcessor`.
- Enriches edges with `green_share` (overlap with parks, forests, meadows, nature reserves via `geopandas` + `shapely`) and `unpaved` flags (`surface`, `tracktype`, `smoothness`, `sac_scale`).
- Routes using `scipy.sparse.csgraph.dijkstra` on precomputed CSR matrices and a projected `scipy.spatial.cKDTree` nearest-node index.
- Exports GPX 1.1 files via `gpxpy`, prints a `rich` summary table, and writes `summary.csv` and `index.html`.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)

## Installation

```bash
uv sync
```

## Usage: `garmin-loops` (Running Loop Generator)

Generate 10–15 km closed running loops starting from any address (any country) or `"lat, lon"` coordinates:

```bash
uv run garmin-loops --start "Hotel Sacher, Vienna" --min-km 10 --max-km 15 --steps 3 --out-dir routes
```

Use a local OSM file or Geofabrik country extract (automatically downloaded and tiled once per country):

```bash
uv run garmin-loops --start "Horní náměstí, Olomouc" --source auto --out-dir routes
uv run garmin-loops --start "49.5938, 17.2509" --source extract --osm-file ./region.osm.pbf
```

### Viewing the Interactive Map (`garmin-loops-show`)

`garmin-loops` writes `routes/index.html` without opening a browser automatically. To view the map, run:

```bash
uv run garmin-loops-show
# or for a custom output directory:
uv run garmin-loops-show --dir routes_brno
```

This starts a local HTTP server on `http://127.0.0.1:<free-port>` in a background thread, opens `index.html` in your default browser, prints the URL, and stops cleanly with `Ctrl+C`.

**Why serve over HTTP instead of opening `file://` directly?**
Pages opened via `file://` send no HTTP `Referer` header, so `tile.openstreetmap.org` blocks tile requests with `403 Access blocked`. Serving over `http://127.0.0.1` together with `<meta name="referrer" content="strict-origin-when-cross-origin">` ensures browsers send a valid `Referer`. The map also includes alternative base layers in the layer control (`OpenTopoMap`, `CartoDB Positron`, and `Esri World Imagery`) alongside the default `OpenStreetMap` layer.

### `garmin-loops` Options

- `--start`: Starting address or `"lat, lon"` (required; works globally).
- `--min-km` / `--max-km`: Minimum and maximum loop length in km (default: `10` / `15`).
- `--steps`: Number of evenly spaced target lengths between min and max (default: `3`).
- `--profiles`: Comma-separated list of profiles from `nature,mixed,far` (default: `nature,mixed,far`).
  - `nature`: strongly prefers parks, forests, meadows, nature reserves, trails (`path`/`track`/`footway`/`bridleway`), and unpaved surfaces; strongly avoids busy roads and roadside sidewalks.
  - `mixed`: moderate preference for green areas/paths, mild avoidance of busy roads.
  - `far`: ordinary quiet-road costs; binary-searches distance to maximize straight-line reach from the start.
- `--variants`: Maximum alternatives per profile and target length (default: `2`, each sharing `< 60%` of edges).
- `--tolerance`: Allowed relative length deviation from target (default: `0.07`, i.e. ±7%).
- `--min-reach-ratio`: Reject `nature`/`mixed` loops whose max distance from the start is below this fraction of loop length (default: `0.12`).
- `--no-learning`: Ignore what earlier runs taught the planner (stops, blockages, liked stretches).
- `--hints` / `--no-hints`: Add hint waypoints to the GPX (default: on, see below).
- `--out-dir`: Output directory for GPX files, `summary.csv`, and `index.html` (default: `routes`).
- `--radius`: Map radius in meters around start (default: `0.6 * max_km * 1000`).
- `--country`: Optional ISO 3166-1 alpha-2 country code filter for Nominatim geocoding.
- `--source`: Map source strategy: `auto`, `overpass`, or `extract` (default: `auto` = cache -> local OSM tile cache -> Overpass).
- `--osm-file`: Path to a local `.osm.pbf` or `.osm` extract file.
- `--region`: Geofabrik region code (`cz`, `sk`, `pl`, `at`, `de`) or path (e.g. `europe/france`).
- `--refresh-data`: Re-download the Geofabrik extract and rebuild the tile and map caches.
- `-v`, `--verbose`: Enable debug logging.

### Hint Waypoints in the GPX (`--hints`)

With `--hints` (the default; `hints=true` in the web API) the GPX gets a few named waypoints at places where earlier runs showed trouble:

- at a junction where you were unsure which way to go: `Vlevo`, `Vpravo` or `Rovne`, worked out from the planned path (a change of heading under 30 degrees counts as straight on);
- at a spot where you learned to wait at least 15 s: `Semafor ~25 s` (`Prejezd ~30 s` for a level crossing).

Names are ASCII only (no diacritics or special characters) and shorter than 20 characters, because watches draw longer names badly. Nothing is added until you have uploaded runs and answered the questions about them, and `--no-hints` switches the waypoints off.

Whether the watch shows these waypoints depends on the model and on how the file gets there. Garmin Connect may ignore or convert waypoints when you import a GPX course, and some watches show them only as points on the map without an alert. If they do not appear, copy the file over USB into the watch's `GARMIN/NewFiles` folder instead (a FIT or TCX course converted from the GPX works the same way); that route keeps the course points as they are.

### Output Files & Metrics (`routes/index.html`, `summary.csv`, GPX)

- `index.html`: Interactive Folium map with color-coded `nature`, `mixed`, and `far` layers, base-map selector (`OpenStreetMap`, `OpenTopoMap`, `CartoDB Positron`, `Esri World Imagery`), a start marker, and popups displaying length, green %, unpaved %, max distance, and overlap.
- `summary.csv` & GPX descriptions:
  - `file`: GPX filename (e.g. `nature_12.5km_1.gpx`).
  - `profile`: Optimization profile (`nature`, `mixed`, `far`).
  - `length_km`: Total loop distance in kilometers.
  - `green_share_pct`: Percentage of loop distance passing through green polygons.
  - `unpaved_share_pct`: Percentage of loop distance on unpaved surfaces or `path`/`track` ways.
  - `max_distance_from_start_km`: Maximum straight-line distance from the start reached along the loop.
  - `overlap_pct`: Percentage of loop distance retracing already-visited streets.

### Known Limitations

- **No elevation data yet**: loops are planned using 2D horizontal distance, surface, highway type, and green-area overlap; elevation gain/grade is not yet factored into edge costs or GPX elevation profiles.

### Map Data Source, Tile Cache & Attribution

- Map data: **© OpenStreetMap contributors** (ODbL).
- On first use of a Geofabrik country extract (or `--osm-file`), `garmin-loops` scans it once with `osmium.FileProcessor` and writes a persistent `0.25°` Parquet/GeoParquet tile cache under the `platformdirs` user data directory. Subsequent runs in the same country load only the tiles intersecting `start ± radius`. Tiles are rebuilt only with `--refresh-data` or when the source extract changes.
- Approximate one-time Geofabrik download sizes for built-in country codes:
  - `cz` (`europe/czech-republic`): ~950 MB
  - `sk` (`europe/slovakia`): ~240 MB
  - `pl` (`europe/poland`): ~1.9 GB
  - `at` (`europe/austria`): ~730 MB
  - `de` (`europe/germany`): ~4.4 GB

## Usage: `garmin-routes` (Waypoint Routing)

Generate a route from a built-in Olomouc preset:

```bash
uv run garmin-routes --preset centrum --target-km 8 -o olomouc.gpx
```

Generate a route with custom start and waypoints (addresses or coordinates):

```bash
uv run garmin-routes --start "Horní náměstí, Olomouc" -w "49.5925,17.2661" -w "Bezručovy sady, Olomouc" -o trasa.gpx
```

### Overpass Configuration

Override the Overpass API endpoints (comma-separated) via the `GARMIN_ROUTES_OVERPASS_ENDPOINTS` environment variable. By default, endpoints are tried in this order:

1. `https://overpass.private.coffee/api/interpreter`
2. `https://overpass-api.de/api/interpreter`

## Web Server (`garmin-routes-web`)

**Jedním klikem (Windows):** dvojklik na `start.cmd`. Při prvním spuštění připraví Python
(`uv sync`) a sestaví webové rozhraní, spustí AI bránu ze sousední složky `..\ai_gate`, pokud
neběží, spustí server a otevře prohlížeč. Volby: `start.ps1 -NoAi` (bez brány), `-NoBrowser`.

Start the local FastAPI backend:

```bash
uv run garmin-routes-web
```

- **Local-only binding & no authentication**: `garmin-routes-web` binds to `127.0.0.1:8004` by default (ports: ai_gate 8000, product-search 8001, MRA 8002, mail-story 8003) and has no authentication, as it is designed as a single-user local application.
- When `web/dist` exists, the server also serves the compiled frontend at `/` with an SPA fallback to `index.html`.

### Převýšení

Každá nalezená trasa dostane stoupání a klesání (sloupec „Stoupání“, lišta vybrané trasy, AI
hodnocení). Výšky jsou z volných dlaždic SRTM (1° × 1°, asi 9 MB, z otevřených „terrain tiles“
na AWS, bez klíče). Stáhnou se při prvním generování v okolí a pak se berou z mezipaměti. Bez
internetu trasa převýšení jen nemá. Vypnout: `GARMIN_ROUTES_ELEVATION=0`.

Volba **Kopce** v zadání („Je mi to jedno“ / „Spíš rovina“ / „Spíš kopce“) přeřadí kandidáty
každého stylu a délky podle stoupání na kilometr, ještě než plánovač vybere varianty (0,03 bodu
skóre za 1 m/km, nejvýš do 40 m/km). Bez výškových dat se volba neuplatní a průběh to řekne. AI
hodnocení dostane přání jako `terrain` a kontrola kódu označí trasu, která mu neodpovídá (rovina:
od 15 m/km, kopce: pod 10 m/km).

### Běhy: hvězdičky, značky a přepočet

- **Hvězdičky** (1–5) na stránce běhu: „Jak se ti běželo?“. Úseky běhu s 4–5 hvězdičkami plánovač
  mírně upřednostní, s 1–2 se jim mírně vyhne (nejvýš 30 % váhy potvrzené odpovědi, časem slábne).
  Hvězdičky nikdy nepřebijí tvou odpověď k místu a nikdy úsek nezavřou. Opětovný klik je zruší.
- **Přepočítat záznam**: rozebere běh znovu (třeba po opravě aplikace). Odpovědi se přenesou na
  stejná místa; odpověď o místě (přejezd, nejasná křižovatka) zůstane, i když zastavení po přepočtu
  zmizí. Když se úloha s plánem už smazala, použije se plán uložený u běhu.
- **Označit místo** na mapě běhu: „Líbilo se mi tu“ nebo „Nepříjemné místo“ a klik na svou trasu
  (nejvýš 40 m od ní). Značka se přichytí na úsek, kudy jsi běžel, a plánovač ji bere jako
  potvrzenou odpověď k tomu úseku: líbivý upřednostní, nepříjemný obejde. Smazat jde ze seznamu
  „Co se stalo cestou“. Běhy rozebrané před touto verzí je potřeba jednou přepočítat (rozbor si
  teprve teď ukládá úseky běhu); značky přepočet přežijí.

### AI přes AI bránu (volitelné)

Jazykové modely aplikace volá jen přes **AI bránu** (`..\ai_gate`) na tomto počítači. Brána drží
klíče, řetěz modelů, útratu a strop placené AI pro všechny programy (product-search, MRA,
mail-story, garmin-routes). Vlastní klíče garmin-routes nemá. Bránu spusť jako první:

```powershell
cd ..\ai_gate; uv run ai-gate serve        # port 8000
cd ..\garmin_routes; uv run garmin-routes-web   # port 8004
```

Co AI dělá:

- **Hodnocení tras**: na stránce výsledků tlačítko „Ohodnotit trasy“. Dva modely různých
  poskytovatelů (dávka brány s `opinions: 2`) najednou porovnají nalezené okruhy podle tvého zadání.
  Každý okruh dostane skóre 1–10 (průměr obou názorů), jednu větu, plusy a minusy a jeden je
  doporučený. Když se modely neshodnou, karta to ukáže. Porovnání s přáním (délka v rozsahu,
  překryv, zatáčky, šířka, povrch, čekání) spočítá aplikace přesně. Minus, který tohle porovnání
  nepotvrdí, se zahodí. Skóre je i ve sloupci „AI“ tabulky tras a na liště vybrané trasy.
  Hodnocení se uloží k úloze (`ai_review.json`) a stejné trasy se znovu neposílají. Rychlé
  hodnocení trvá obvykle do půl minuty; „Důkladnější názor“ se zeptá jen nejsilnějších modelů brány
  (`quality: "best"`, lhůta 120 s), píše lépe, ale může trvat až dvě minuty.
- **Shrnutí běhu**: na stránce běhu tlačítko „Shrnout běh“. Model porovná běh s plánem (kolik
  plánu jsi dodržel, co stálo čas) a navrhne, co zkusit příště. Uloží se k běhu a znovu se ptá,
  až když odpovíš na otázky k místům.
- **Návrh k vlastní poznámce** po běhu (semafor, přejezd, …). Nic se neuloží, dokud to nepotvrdíš.

Co odchází: u hodnocení jen čísla o trasách, přání ze zadání a tvé hvězdičky u posledních běhů
(profil, délka, tempo, počet zastavení); u shrnutí běhu čísla, druhy
událostí, minuta běhu a druh místa z mapy; u poznámky její text, druh události, délka zastavení a
okolí z mapy. Nikdy souřadnice, adresa startu, názvy míst ani souborů (a do shrnutí běhu ani
poznámky). Ve veřejném režimu je AI vždy vypnutá.

Nastavení (proměnné prostředí nebo `.env`, vzor je v `.env.example`):

- `GARMIN_ROUTES_AI_GATE_URL`: adresa brány (výchozí `http://127.0.0.1:8000`, prázdná = AI vypnutá).
  Mimo tento počítač jen s `GARMIN_ROUTES_AI_GATE_TOKEN`.
- `GARMIN_ROUTES_AI_ALLOW_PAID=1`: povolí placené modely (výchozí jen bezplatné; strop hlídá brána).
- `GARMIN_ROUTES_AI_NOTES_LOCAL=1`: poznámky k místům čte jen model na tomto počítači (Ollama v
  bráně, `only_providers: ["local"]`). Text neodejde, ale návrh trvá i několik minut.

Útrata: řádek pod hodnocením tras, nebo `uv run garmin-tools ai`.

## Zveřejnění přes tunel

Aplikaci můžeš na pár hodin ukázat kamarádům z vlastního počítače. Server dál poslouchá jen na
`127.0.0.1`, ven ho vystaví tunel. Veřejný režim zapneš proměnnou prostředí a bez hesla se vůbec
nespustí.

```powershell
$env:GARMIN_PUBLIC = "1"
$env:GARMIN_PUBLIC_PASSWORD = "nejake-dlouhe-heslo"   # aspoň 8 znaků, povinné
$env:GARMIN_PUBLIC_USER = "runner"                     # volitelné, výchozí je "runner"
$env:GARMIN_CONTACT = "tvuj@email.cz"                  # volitelné, jde do User-Agent pro Nominatim
uv run garmin-routes-web
```

Ve druhém okně spusť tunel. Například Cloudflare Quick Tunnel je zdarma a nepotřebuje účet
(`winget install Cloudflare.cloudflared`):

```powershell
cloudflared tunnel --url http://127.0.0.1:8004
```

Vypíše adresu `https://….trycloudflare.com`. Pošli ji kamarádům spolu s jménem a heslem, prohlížeč se
na ně zeptá sám. Po skončení zavři okno tunelu a adresa přestane fungovat.

Co veřejný režim mění:

- Každý požadavek (včetně webu, SSE a stahování) vyžaduje HTTP Basic přihlášení. Otevřený zůstává
  jen `/api/health`. Po 10 neúspěšných pokusech za minutu z jedné adresy server chvíli odpovídá 429.
- Najednou se počítá jedna trasa a nejvýš 3 další čekají, jinak přijde 429 s textem „Teď se počítá
  jiná trasa, zkus to za chvíli.“
- Limity zadání: nejvýš 20 km, 3 délkové kroky, 2 varianty a okruh 12 000 m. Hledání adres je
  omezené na 20 za minutu z jedné adresy a výsledky se 24 hodin ukládají do paměti.
- Start musí ležet v zemi, pro kterou už jsou na tvém počítači hotová mapová data. Nic se
  nestahuje automaticky; jinak přijde „Pro tuto oblast zatím nemáme mapová data.“ Data si před
  zveřejněním postav sám.
- Vypnuté jsou nahrávání běhů, naučená data, změny stavu tras a stavění dat (odpověď 403). Trasy
  se počítají bez naučených poznatků a bez hint waypointů.
- Chyby ukazují jen obecnou českou hlášku; cesty a stack trace zůstanou v logu serveru. Odpovědi
  mají hlavičky `X-Content-Type-Options`, `Referrer-Policy` a `X-Frame-Options`. Dokumentace
  `/docs` je skrytá a IP adresa klienta se čte z `X-Forwarded-For` jen v tomto režimu.
- Přihlašovací jméno se u neúspěšných pokusů zapisuje do logu, heslo nikdy.

Heslo posílej jinou cestou než odkaz a po akci ho změň (ukonči server a příště nastav jiné).

## Distribuce projektu

Úklid dočasných souborů a příprava čistého distribučního ZIP archivu:

```bash
uv run garmin-tools clean --dry-run
uv run garmin-tools clean
uv run garmin-tools clean --outputs
uv run garmin-tools clean --data
uv run garmin-tools zip
uv run garmin-tools clean --zip --build

## Development & Tests

Run the offline test suite:

```bash
uv run pytest
```
