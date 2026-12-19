# garmin-routes

Generátor běžeckých okruhů z OpenStreetMap pro hodinky Garmin, s učením z odběhnutých záznamů.
Python (uv, FastAPI) v `src/garmin_routes`, webové rozhraní (Vite, React 19, TanStack Query, shadcn na
base-ui, Tailwind 4) ve `web/`. Komponenty, téma, klient API a nastavení Vite, Vitest a TS bere web ze
sdílené knihovny web-kit (`@ui`, `@kit`, tag ve `web/package.json`, správce product_search). Nové
obecné komponenty jdou žádostí do web-kit; v aplikaci jen doména (mapa, stránky).

## Příkazy
- Testy: `uv run pytest -q -p no:cacheprovider` · lint: `uv run ruff check src tests`
- Web: `cd web; npm test; npx tsc -b; npm run build` (server servíruje `web/dist`)
- Server: `uv run garmin-routes-web`, port **8004** (`GARMIN_ROUTES_PORT`). Porty na tomto počítači:
  ai_gate 8000, product-search 8001, MRA 8002, mail-story 8003. Vite proxy (`web/vite.config.ts`)
  míří na 8004.
- Typy API pro web: po změně schémat vygeneruj `web/src/lib/api-types.ts` z `/openapi.json`
  (`npm run gen:api` při běžícím serveru).
- Kritéria hotovosti: `docs/ACCEPTANCE.md`, `uv run python -m garmin_routes.tools.acceptance`.
- AI stav a útrata: `uv run garmin-tools ai`.

## AI
- Jediná cesta k jazykovým modelům je AI brána `..\ai_gate` přes `src/garmin_routes/ai/gate.py`
  (`client: "garmin-routes"`), tenkou vrstvu nad sdílenou knihovnou gate-client (správce ai_gate,
  tag v `pyproject.toml`). Co v knihovně chybí, jde žádostí do ai_gate, nekopíruje se. Testy:
  `tests/gate_support.py` nad `gate_client.testing.FakeGate`. Žádné vlastní klíče ani SDK poskytovatelů (hlídá
  `tests/test_no_own_ai.py`). Pravidla pro klienty: `..\ai_gate\docs\AI_ECONOMY.md`.
- `allow_paid` jen s `GARMIN_ROUTES_AI_ALLOW_PAID`; nikdy výchozí.
- Modelu nikdy neposílej souřadnice, adresu startu, názvy míst ani souborů. Co model smí vidět:
  `ai/review.py` (`route_facts`, `route_checks`, `runner_wishes`), `ai/history.py`
  (`rated_runs`), `ai/run_review.py` (`run_facts`), `learning/advisor.py`.
- Čísla porovnává kód (`route_checks`), model jen váží a píše česky. Minus, který kontrola
  nepotvrdí, zahodí `keep_supported`. Odpovědi se ověřují a ukládají (`ai_review.json` u úlohy i běhu).
- Hodnocení tras: dva názory přes `Gate.opinions` (dávka brány), skóre se průměruje. „Důkladnější
  názor“ (`fresh`) = `quality: "best"`, `deadline_s` 120 (brána dá jednomu modelu polovinu lhůty).
- Ve veřejném režimu (`GARMIN_PUBLIC=1`) je AI vypnutá.

## Pravidla
- Žádný test nesmí volat AI ani síť (`tests/conftest.py` vypíná bránu i stahování výšek
  `GARMIN_ROUTES_ELEVATION=0`; falešná brána je `tests/gate_support.py`, výšky se testují se
  syntetickou dlaždicí přes `ElevationSource(fetch=...)`).
- Texty pro uživatele česky; kód a komentáře anglicky.
- Sousední projekty (`..\ai_gate`, `..\product_search`, `..\mra`, `..\mail_story`) neměň; co je
  potřeba od brány, zapiš do `docs/AI_GATE_REQUESTS.md` a řekni uživateli.
