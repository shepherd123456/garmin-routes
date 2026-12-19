# Zadání a skutečný stav

Stav ke dni **14. 12. 2026**. Porovnal jsem, co slibují tyto zdroje, s kódem a testy v repozitáři:

- `SPEC.md` (původní zadání webové aplikace, části A–E, body 1–15),
- `docs/history/prompts/*.md` (etapy 01–21, včetně `PLAN-uzivatelsky-postup.md` a `09-learn-planner.md`),
- `README.md`, `README.cs.md`, `docs/REFERENCE.md`, `docs/ACCEPTANCE.md` (co aplikace tvrdí dnes),
- `git log --oneline` (etapy 22–29 bez souborů se zadáním; popisují je zprávy commitů).

Jak jsem ověřoval: grep endpointů, komponent, textů, voleb CLI a názvů testů; `uv run garmin-loops --help`
a `garmin-tools --help`; spustil jsem jen vybrané testy backendu (33 testů z `docs/ACCEPTANCE.md` +
`tests/test_acceptance.py`: 36 prošlo; `test_width`, `test_turns`, `test_hints`, `test_tools`,
`test_public_mode`, `test_upload_matching`, `test_api_jobs`: 180 prošlo). `pytest --collect-only` najde
440 testů. Testy webu (Vitest) jsem kvůli paměti **nespouštěl**: frontend je ověřený čtením kódu a názvů
testů, ne během.

Pozor na číslování: čísla etap v commitech nesedí s čísly souborů v `docs/history/prompts/` (viz „Protiřečí si“).

## Hotovo

**Backend API (SPEC část A)**
- Nastavení přes pydantic-settings, 127.0.0.1, data přes platformdirs, CORS pro dev: `src/garmin_routes/api/settings.py`.
- Endpointy s Pydantic v2, tagy a operation_id: `/api/health`, `/api/geocode`, `/api/jobs` (+ status, SSE `events`, `routes` GeoJSON se startovním bodem, `routes.zip`), `/api/routes/{id}.gpx`, `/api/data/status`, `/api/data/build`: `api/routers/*.py`, `api/schemas.py`; testy `tests/test_api_jobs.py` (validace, životní cyklus, GPX a ZIP, první SSE událost, path traversal).
- Geokódování: zámek, 1 dotaz/s, cache, hledání až na odeslání: `api/routers/geocode.py`, `tests/test_api_geocode_data.py`.
- Úlohy v `ProcessPoolExecutor(max_workers=1)`, `status.json`, SSE po 500 ms, mazání úloh po 7 dnech, zámek stavby dlaždic, průběh s hláškou o jednorázových 20 minutách: `api/runner.py`, `api/storage.py::cleanup_old_jobs`, `api/locks.py`; `tests/test_api_runner.py`.
- `web/dist` přes `app_kit.web.mount_spa` s fallbackem na `index.html`; bez sestavení stránka vysvětlí, co udělat: `api/app.py`, `tests/test_api_runner.py::test_spa_static_files_and_fallback`, `tests/test_missing_frontend.py`.
- Ruff v `pyproject.toml`; testy offline (`tests/conftest.py` vypíná AI i výšky).

**Základ frontendu a stránky (SPEC části B a C)**
- `main.tsx` (StrictMode > QueryClientProvider > BrowserRouter > App), `App.tsx` s Layout a vnořenými stránkami, složka na stránku (`pages/<Stránka>/components|hooks`).
- Zustand `stores/ui.ts` (curried `create`, persist s `partialize`, devtools jen v dev), selektory a `useShallow`, test resetu `stores/ui.test.ts`; `selectedRouteId` se nuluje při změně úlohy (`pages/Results/index.tsx`).
- Typový klient: `gen:api` (openapi-typescript), `lib/api.ts` (openapi-fetch), `lib/queries.ts` (TanStack Query). Prettier, Vitest + Testing Library.
- Layout: horní lišta, tmavý režim s přepínačem, sonner: `pages/Layout/index.tsx`, `Layout.test.tsx`.
- Generovat: react-hook-form + zod, hledání adresy na odeslání, výběr kandidáta, klik do mapy, rozsah 3–50 km (výchozí 10–15), kroky, profily, varianty, pokročilé volby: `pages/Generate/*`, `GeneratePage.test.tsx`.
- Výsledky: průběh ze SSE s fázemi a poznámkou o jednorázové stavbě dat, mapa, řaditelná tabulka, filtr profilů (store), výběr řádku, GPX po řádcích, ZIP: `pages/Results/*`.
- Data: stav dlaždic, velikost, datum, obnova s potvrzením, varování po 90 dnech: `pages/Data/*`, `DataPage.test.tsx`.

**Mapa (SPEC část D, bod 13)**
- MapLibre přes react-map-gl, přepínatelné podklady OpenTopoMap a Esri s atribucí, barvy profilů (zelená, modrá, oranžová), vybraná trasa silnější, start, legenda, přiblížení na trasy, poskytovatel za rozhraním: `components/map/*`. (Výchozí podklad se změnil, viz „Už neplatí“.)

**Etapy 01 a 03: šířka cest a plynulost (backend)**
- Tabulka odhadů šířek, zpevněné a měkké povrchy v `config.py`; parser šířek; atributy `width_m`, `width_source`, `soft_surface`; verze dlaždic a obohacení zvednuté; filtr až při routování; přichycení startu ke komponentě filtrovaného grafu s českou hláškou; metriky `narrowest_m`, `width_estimated_pct`: `tests/test_width.py` (23 testů).
- `turns.py` (Douglas-Peucker, zatáčky nad 45° a 90°), hranové routování s penalizací zatáček bez otoček, cache, fallback nad 6 mil. oblouků, `--straightness`, pole v API: `edge_routing.py`, `tests/test_turns.py`.
- CLI `--min-width`, `--avoid-soft-surfaces`, `--straightness` existují (`uv run garmin-loops --help`).

**Etapa 05: `garmin-tools`**
- `garmin-tools clean` (jen `--outputs`, `--data` s dvojím potvrzením, `--dry-run`, `--yes`): `tools/clean.py`, `tests/test_tools.py`. Cache, sestavení a zip dělá sdílený `uv run devtool clean` / `devtool zip` (dřívější `garmin-tools zip` a `clean --zip` zanikly). Sekce v README se přesunula, viz „Už neplatí“.

**Etapy 06–09: analýza běhu, registr tras, nahrání, učení plánovače**
- Import GPX/FIT (fitdecode), limit 20 MB, map matching (leuvenmapmatching) s restartem za mezerou v mapě, události stop / skipped_segment / detour / reversed / slow_segment, metriky, SQLite s migracemi, `/api/runs` (+ PATCH událostí, DELETE), `garmin-tools learn`: `learning/*`, `tests/test_learning.py` (49 testů).
- Názvy podle míst, kódy ze bezpečné abecedy, registr se stavy proposed → chosen → ran → learned, `GET/PATCH /api/routes`, `POST /api/routes/{id}/choose`, názvy GPX souborů: `naming.py`, `learning/registry.py`, `tests/test_naming.py` (44 testů).
- ZIP/FIT/FIT.GZ/GPX/TCX podle obsahu, ochrana ZIPu, pořadí kandidátů a návrh nad 0,7, `POST /api/runs/{id}/confirm`: `learning/importer.py`, `learning/matching_plan.py`, `tests/test_upload_matching.py`.
- Násobitele úseků, cena zastávek, vyloučené úseky, poločas 90 dní, strop 0,7–3,0, automatické nálezy nejvýš 30 %, `use_learning` / `--no-learning`, `expected_stop_s`, `learned_items_used`, česká hláška: `learning/model.py`, `tests/test_learn_planner.py`; AC-09 až AC-12.

**Etapa 10: tok v rozhraní**
- Lišta vybrané trasy: název, kód, přejmenování tužkou, „Poběžím tuto trasu“ se třemi kroky, odhad zdržení: `SelectedRouteBar.tsx`, `SelectedRouteBar.test.tsx`.
- Sbalený oddíl „Dřívější trasy“ na hlavní stránce: karty, stavové štítky s tooltipem, minimapa, filtr, „Nahrát běh“, banner „Čeká na záznam“: `pages/Routes/RoutesList.tsx`.
- „Nahrát běh“ jako průvodce o 5 krocích, návrh trasy, 10 kandidátů, „Běžel jsem bez plánu“, otázky po jedné s „Přeskočit“, odkaz `/upload?route=`: `pages/Upload/*`, `UploadPage.test.tsx`.
- `/runs/:runId`: karty plán × skutečnost, mapa (plán modře čárkovaně), seznam událostí, „Uložit poučení“: `pages/Runs/*`. `/learned`: mapa, tabulka, Vypnout / Smazat, obecný přepínač učení: `pages/Learned/*`.

**Etapy 11, 12, 16, 17, 18, 20, 21 a etapy 22–29 z commitů**
- 11: body s nápovědou v GPX (`Vlevo`/`Vpravo`/`Rovne`, `Semafor ~25 s`), `--hints/--no-hints`, `hints` v API: `hints.py`, `tests/test_hints.py` (19 testů); poznámka o hodinkách v `docs/REFERENCE.md`.
- 12: veřejný režim (Basic auth, `/api/health` otevřené, limity, fronta 429, země bez dlaždic, vypnuté osobní endpointy, žádné cesty v chybách, bezpečnostní hlavičky, X-Forwarded-For jen veřejně, User-Agent s kontaktem, cache 24 h): `api/public.py`, `api/security.py`, `tests/test_public_mode.py` (31 testů); AC-15, AC-16.
- 16: návrh k vlastní poznámce `POST /api/runs/{id}/events/{id}/suggest` (503/404/502, nic neukládá), `llm` v `/api/health`, potvrzení v rozhraní: `learning/advisor.py`, `tests/test_advisor.py`; AC-04 až AC-06. (Cesta k modelu se změnila, viz „Už neplatí“.)
- 17: v hlavičce Generovat / Moje trasy / Nahrát běh, „Co se naučilo“ a „Mapová data“ v patičce: `pages/Layout/index.tsx`.
- 18 a etapy 27–28: stoupání a klesání ze SRTM s cache dlaždic, sloupec a lišta ve výsledcích, přání terénu ve formuláři, bez dat se přání přeskočí: `elevation.py`, `tests/test_elevation.py`, `tests/test_terrain.py`; AC-32 až AC-38.
- 20 (v commitech „Stage 19“): `learning/report.py`, `GET /api/learned/report`, karta zprávy a „Podrobnosti po místech“, `docs/ACCEPTANCE.md` a nástroj `garmin_routes.tools.acceptance`; AC-13, AC-14.
- 21 a etapa 25: hvězdičky běhu jako slabý signál (nejvýš 30 %, nikdy nezavřou úsek, potvrzená odpověď má přednost), věty ve zprávě: `tests/test_learn_planner.py::test_stars_*`; AC-29 až AC-31.
- 22–23b: AI jen přes bránu (`ai/gate.py`, `tests/test_no_own_ai.py`), hodnocení tras dvěma názory s průměrem, zahazování nepotvrzených minusů, sloupec AI, „Důkladnější názor“ (`quality: "best"`, 120 s), shrnutí běhu, lokální poznámky, `garmin-tools ai`: `ai/review.py`, `ai/run_review.py`, `tests/test_route_review.py`, `tests/test_run_review.py`; AC-18 až AC-26.
- 24–24b: rychlost řídkých záznamů, přepočet záznamu se zachováním odpovědí i bez úlohy: `tests/test_learning.py`; AC-27, AC-28.
- 26 (= zadání 19, bod 1): `start.cmd` / `start.ps1` (uv sync, sestavení webu, spuštění brány a serveru, otevření prohlížeče). Bod 2 zadání 19 pokrývá upozornění ve formuláři (`DataAvailabilityNotice.tsx`) a průběh ve výsledcích.
- 29: map matching celého běhu, značky „Líbilo se mi tu“ / „Nepříjemné místo“ na mapě běhu: `tests/test_marks.py`, `RunPage.test.tsx`; AC-39 až AC-42.
- Pozdější opravy: rychlejší hledání (`test_a_limited_leg_search_finds_the_same_way_as_a_full_one`), varování u mapy starší 90 dní, souběžná cesta a mezera v matchingu nejsou odchylka (`tests/test_learning.py`), čtečka poznámek `python -m garmin_routes.tools.notes` (`tests/test_notes_tool.py`).

## Chybí nebo je jen zčásti

### Doděláno 14. 12. 2026 (podle tohoto porovnání)

1. **Šířka cest, měkké povrchy a plynulost ve webu** (`docs/history/prompts/02`, `docs/history/prompts/04`): volby ve formuláři
   (krok 3), nejužší úsek s poznámkou o odhadu a zatáčky na km na liště a v tabulce. AC-43, AC-44.
2. **Návod pro netechnického uživatele** (`docs/history/prompts/10b`, body 1–6): stránka `/guide`, „?“ v hlavičce,
   návod v okně u nahrání, přívětivé chyby (`lib/friendlyError.ts`), pruh „4 kroky“. AC-45 až AC-48.
3. **Spuštění dvojklikem** (`docs/history/prompts/13`): `start.cmd` se při chybě nezavře, `start.ps1` nabídne
   instalaci uv a Node.js přes winget, vysvětlí obsazený port, `shortcut.cmd` dá ikonu na plochu,
   kroky v README.cs. Místo `Instalovat.bat` a `Spustit.bat` jeden `start.cmd`, který obojí umí. AC-50.
4. **Stoupání na kartě v „Moje trasy“** (`docs/history/prompts/18`, bod 2).
5. **Plán vybrané trasy po 7 dnech** (`docs/history/prompts/07` bod 4, `docs/history/prompts/08` bod 2): úklid vynechá úlohy,
   ze kterých byla trasa vybrána, odběhnuta nebo naučena; nečitelný registr nesmaže nic. AC-49.
   Úlohy smazané před touto opravou vrátit nejde.
6. **`garmin-tools --help` do roury na Windows**: všechny příkazy píšou UTF-8.

### Zbývá

Nic. Doplněno později téhož dne:
- štítek „Min. šířka cest: N m“ u nadpisu výsledků (`min_path_width_m` v GeoJSONu úlohy);
- mapa z `garmin-loops-show` už nenabízí podklad CARTO, který nově chce klíč. Zůstávají
  OpenStreetMap (výchozí, s hlavičkou referrer podle pravidel OSM), OpenTopoMap a Esri, vše bez
  registrace a plateb.

## Už neplatí

- **Hvězdičky u každého místa** (`docs/history/prompts/21`, body 1 a 3): nahradily je značky míst z etapy 29
  (líbilo / nepříjemné), které plánovač přímo používá. Hvězdičky zůstávají u celého běhu.
- **Google Maps** (SPEC D14, volitelné): potřebují klíč a účet s platbami; mapa běží zdarma na
  OpenFreeMap, OpenTopoMap a Esri. Jen na přání uživatele.

- **Port 8000 → 8004** (SPEC A1, B8 `gen:api`; `docs/history/prompts/13-launcher.md`, bod 3). Port 8000 patří AI bráně (commit 7ca5d82, komentář v `api/settings.py`, `CLAUDE.md`).
- **Aider a Gemini jako nástroj pro psaní kódu.** Týká se `docs/history/prompts/run-stage.ps1`, `docs/history/prompts/README.txt`, limitu Hydrogenu a rady „spouštěj fázi 10 po částech“ v `PLAN-uzivatelsky-postup.md`, oddíl 4. Pozdější etapy psal Claude Code (README, „How it was built“). Zadání v `docs/history/prompts/` zůstávají jako historie.
- **Vlastní klíč a volání Gemini.** Týká se `GEMINI_API_KEY` / `GARMIN_LLM_API_KEY`, `llm_base_url`, `llm_model` a přímého volání `/chat/completions` (`docs/history/prompts/16-llm-note-suggestions.md`, body 1–2) a dotazu na klíč při spuštění (`docs/history/prompts/19-one-click-start.md`, bod 1). Všechna AI jde jen přes AI bránu, projekt nemá klíče ani SDK (etapa 22, commit 7ca5d82; `tests/test_no_own_ai.py`, AC-20).
- **Hodnocení tras jedním modelem s „druhým názorem“ od jiného modelu** (etapa 22). Nahradily ho dva názory najednou (etapa 23) a „Důkladnější názor“ přes `quality: "best"` (etapa 23b).
- **Obrázek trasy pro AI** (`docs/AI_GATE_REQUESTS.md`, bod 2): stažen 14. 12. 2026 (commit 1a2de92). Vyžadoval by změnu pravidel soukromí.
- **Výchozí podklad OpenFreeMap** (SPEC D13). Výchozí je rastr OpenStreetMap (`components/map/basemaps.ts`), změna v commitu 5163976 „Map shows routes“. Důvod v commitu není (neověřeno).
- **TanStack Table** (SPEC C11). Balíček `@tanstack/react-table` byl odebrán v commitu 5163976, tabulka je vlastní, řaditelná (`RoutesTable.tsx`). Důvod není uveden.
- **ESLint** (SPEC B8). Šablona frontendu měla od začátku oxlint (commit b9fa36d, `web/.oxlintrc.json`). Místo react-router v7 je v8 (aktualizace).
- **Persist jen pro motiv a podklad** (SPEC B6). Ve store se trvale ukládá i `useLearning` (etapa 10a, přepínač „Zohlednit moje běhy při hledání“).
- **Navigace s pěti položkami** (`docs/history/prompts/10-frontend-flow.md`, bod 5). Nahradilo ji minimální UI (`docs/history/prompts/17-minimal-ui.md`): tři položky v hlavičce, zbytek v patičce.
- **Přepínač „Jen občas“ a pevná sada odpovědí** (`docs/history/prompts/10-frontend-flow.md`, bod 3). Etapy 14–15 (commity d781361, 8a9ceb3) ho nahradily otázkou „Bude to tam i příště?“ (Asi ano / Spíš jen tentokrát), třemi odpověďmi a vlastní poznámkou. Ptá se nejvýš na 7 nejdůležitějších míst (`MAX_QUESTIONS` v `web/src/lib/runs.ts`).
- **Názvy stavů tras** (`docs/history/prompts/10-frontend-flow.md`, bod 2: „Čeká na záznam“ jako stav). Stav `ran` se teď jmenuje „Záznam nahrán“ (etapa 15, „clearer route states“). „Čeká na záznam“ zůstal v banneru pro vybrané trasy.
- **Hvězdičky 0–5** (`docs/history/prompts/21-star-ratings.md`). Hodnotí se 1–5 a opětovný klik hodnocení zruší (etapa 25, commit 4fcc68a).
- **Instalátor `Instalovat.bat` / `Spustit.bat` a složka `scripts/`** (`docs/history/prompts/13-launcher.md`). Nahradily je `start.cmd` a `start.ps1` (etapa 26). Co z původního slibu chybí, je v bodě 7 výše. Node.js 20+ → README dnes chce 22+.
- **Sekce README „Distribuce projektu“, „Zveřejnění přes tunel“, „Pro koho nejsou příkazy“ a vývojářské sekce ze SPEC E15** (`docs/history/prompts/05-tools.md`, bod 10; `12-public-mode.md`, bod 6; `13-launcher.md`, bod 5). README se přepsalo pro cizí čtenáře v angličtině a češtině (commit fe57a45). Podrobnosti jsou anglicky v `docs/REFERENCE.md` („Maintenance“, „Public mode through a tunnel“) a ve `web/README.md` (pravidla stavu, `gen:api`). Česká sekce pro laiky nikde není (bod 7).
- **Aider artefakty v `garmin-tools clean`** (`docs/history/prompts/05-tools.md`, bod 1). Pořád se mažou, s přechodem na Claude Code ale ztratily význam. Neškodí.

## Protiřečí si

Stav 14. 12. 2026 večer: rozpory 1, 2, 4 a 6 jsou vyřešené (odstavec v `AI_GATE_REQUESTS.md` opraven,
volby jsou ve webu, kritéria AC-43 až AC-50 pokrývají zadání 02, 04, 10b a 13, vybrané trasy úklid
nemaže). Bod 3 platí jen pro `Instalovat.bat`, které nahradil `start.cmd` se `shortcut.cmd`; bod 5
je historický.

1. **`docs/AI_GATE_REQUESTS.md` sám se sebou.** Tabulka „Co dnes volá“ a oddíl „Stav“ říkají, že „Důkladnější názor“ posílá `quality: "best"`, a totéž tvrdí `CLAUDE.md`, `docs/REFERENCE.md` i kód (`ai/review.py`). Poslední odstavec bodu 1 ale tvrdí „garmin-routes dnes `quality: "best"` nepoužívá“ a „uživatel uvidí ‚Hodnocení se nepodařilo‘ místo ‚zkus to za N s‘“. Ten odstavec je z doby před etapou 23b a bod 1 je podle oddílu „Stav“ v bráně hotový.
2. **README × webová aplikace.** `README.md` i `README.cs.md` („What it does“ / „Co umí“) uvádějí jako volby minimální šířku cesty, vyhnutí se měkkým povrchům a plynulejší trasy. Ve webovém formuláři nejsou (body 1–2 výše), jen v CLI a API. `docs/REFERENCE.md` je správně uvádí jen u `garmin-loops`.
3. **`PLAN-uzivatelsky-postup.md` × stav.** Cesta uživatele počítá s „Instalovat.bat“ a ikonou „Garmin trasy“ na ploše (krok 0) a s tlačítkem „Jak ho získám? Návod krok za krokem“ (krok 3). Oddíl 5 říká, že texty jsou ve `web/src/lib/copy.ts` a `guideCopy.ts`. Nic z toho neexistuje. Texty jsou rozdělené do `copy.ts` u jednotlivých stránek a `guideCopy.ts` není.
4. **`docs/ACCEPTANCE.md` × zadání.** Dokument říká „Aplikace je hotová, když projdou všechny řádky“ a nástroj pak vypíše „HOTOVO“. Žádné kritérium ale nepokrývá zadání 02, 04, 10b a 13, takže verdikt HOTOVO nic neříká o bodech 1–7 výše.
5. **Číslování etap.** Čísla v commitech nesedí se soubory v `docs/history/prompts/`. Commit „Stage 10b“ (6c72611) je druhá půlka zadání 10, ne `10b-beginner-guide.md`. „Stage 13“ je oprava koridoru, ne `13-launcher.md`. Zadání 20 se udělalo jako „Stage 19“, zadání 21 jako „Stage 25“, zadání 18 jako „Stage 27–28“, zadání 19 jako „Stage 26“. Commity „Stage 14“ a „Stage 15“ nemají soubor se zadáním. `docs/history/prompts/README.txt` popisuje jen „01..12“.
6. **SPEC A3 × zadání 07 a 08.** SPEC chce mazat úlohy po 7 dnech. Registr tras ze zadání 07 a 08 přitom počítá s tím, že se k vybrané trase později přiřadí odběhnutý záznam, a geometrii bere ze složky úlohy. Obojí naráz platit nemůže (bod 10 výše).
