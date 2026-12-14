# garmin-routes

[English](README.md) · Česky

**Plánovač běžeckých okruhů, který se učí z toho, co jsi opravdu odběhl.**

Vybereš start a vzdálenost a aplikace naplánuje okruhy nad daty OpenStreetMap ve třech stylech:
zeleně a v klidu, mix, nebo co nejdál od domova. Trasy pak vyexportuje jako GPX pro hodinky
Garmin. Po běhu nahraješ záznam a aplikace ho přiřadí k mapě. Najde, kde jsi stál na semaforu,
kde jsi uhnul z plánu nebo zpomalil, a položí pár krátkých otázek. Tvoje odpovědi, hvězdičky
a označená místa pak ovlivní další plány. Plánovač obejde dlouhé čekání i místa, která se ti
nelíbila, a upřednostní úseky, kde se ti běželo dobře.

Rozhraní aplikace je česky. Kód, API a podrobná dokumentace jsou anglicky.

![Plánování okruhů od startu](docs/screenshots/generate.png)
![Okruhy na mapě s jejich parametry](docs/screenshots/results.png)
![Běh porovnaný s plánem](docs/screenshots/run.png)

## Co umí

- **Plánování okruhů.** Uzavřené okruhy mezi minimální a maximální délkou. Každý okruh se hodnotí
  podle podílu zeleně a nezpevněných cest, dosahu, opakovaných ulic a ostrých zatáček.
  - Volby: minimální šířka cesty, vyhnout se měkkým povrchům, plynulejší trasy s méně zatáčkami
    a přání rovinaté nebo kopcovité trasy.
- **Převýšení.** Stoupání a klesání každého okruhu z volných výškových dat SRTM. Dlaždice se
  stáhnou jednou a pak se berou z mezipaměti.
- **GPX do hodinek.** Krátké názvy bez diakritiky. Volitelně body s nápovědou: kde jsi minule
  váhal na křižovatce a kde obvykle čekáš na semaforu.
- **Učení z běhů.** Nahraješ záznam FIT nebo GPX a aplikace:
  - přiřadí běh k mapě (skrytý Markovův model),
  - najde zastavení, vynechané úseky, odbočky a zpomalení,
  - porovná běh s plánem.

  Odpovědi jedním ťuknutím („semafor“, „přejezd“, „neprůchodné“, „nepříjemné“), hodnocení běhu
  hvězdičkami 1–5 a místa označená na mapě se promítnou do ceny úseků a očekávaného čekání
  v uzlech. Starší poznatky slábnou s poločasem 90 dní. Vše naučené jde prohlédnout, vypnout nebo
  smazat položku po položce.
- **AI hodnocení (volitelné).** Dva jazykové modely od různých poskytovatelů porovnají okruhy
  s tvým zadáním a napíšou krátký verdikt. Shrnutí běhu navrhne, co zkusit příště.
  - Všechna čísla a porovnání počítá kód. Modely jen váží a píšou.
  - Minus, který kód nepotvrdí, se zahodí.
  - Modely nikdy nevidí souřadnice, adresy ani názvy míst.
  - Potřebuje samostatnou místní AI bránu (viz [AI](#ai-volitelné)).
- **Sdílení na odpoledne.** Veřejný režim s heslem a přísnými limity jde vystavit přes tunel.
  AI, nahrávání běhů a naučená data jsou v něm vypnuté.

## Technologie

| Část | Technologie |
| --- | --- |
| Plánování tras | Python 3.12, NetworkX, Dijkstra ze SciPy nad řídkými maticemi, hranový graf pro penalizaci zatáček, scikit-learn pro shlukování kandidátů |
| Mapová data | OpenStreetMap z výřezů Geofabrik (jednou rozdělených do dlaždic GeoParquet přes `osmium`) nebo z Overpass; GeoPandas a Shapely pro podíl zeleně |
| Rozbor běhů | Import FIT/GPX, `leuvenmapmatching` (HMM) s navazováním přes díry v mapě, detekce událostí v NumPy, SQLite s migracemi schématu |
| API | FastAPI, Pydantic v2, server-sent events pro průběh úloh |
| Web | React 19, Vite, TanStack Query, MapLibre GL, shadcn/ui na Base UI, Tailwind CSS 4, typy generované z OpenAPI |
| Kvalita | pytest (430+ offline testů, bez sítě a bez AI), Vitest, Ruff, oxlint, kontrola TypeScriptu, spustitelná kritéria hotovosti |

## Rychlý start

Potřebuješ Python 3.12+, [uv](https://docs.astral.sh/uv/) a Node.js 22+.

```bash
uv sync
cd web && npm ci && npm run build && cd ..
uv run garmin-routes-web          # http://127.0.0.1:8004
```

Na Windows stačí dvojklik na `start.cmd`. Udělá všechno výše a otevře prohlížeč.

**Bez příkazové řádky (Windows):**
1. Rozbal projekt do složky, třeba do Dokumentů.
2. Dvakrát klikni na `start.cmd`. Když chybí uv nebo Node.js, okno nabídne jejich instalaci
   (napiš A a Enter). Pak okno zavři a klikni na `start.cmd` znovu. První spuštění trvá pár minut.
3. Aplikace se otevře v prohlížeči. Okno s textem nech otevřené, dokud aplikaci používáš;
   ukončíš ji klávesami Ctrl a C.
4. Jednou dvakrát klikni na `shortcut.cmd`: na ploše přibude ikona **Garmin trasy**.

Když píše, že port používá jiný program, zavři ho, nebo nastav jiný port (návod vypíše okno).

Při prvním okruhu v nové zemi aplikace stáhne její výřez OpenStreetMap z Geofabriku a jednou ho
rozdělí do dlaždic. Pro Česko je to asi 950 MB a zhruba 20 minut. Další okruhy v téže zemi trvají
od několika sekund do jedné až dvou minut.

K dispozici jsou i nástroje pro příkazovou řádku, třeba:

```bash
uv run garmin-loops --start "Horní náměstí, Olomouc" --min-km 8 --max-km 12
```

### Světlá mapa CARTO (volitelné)

Kromě map OpenStreetMap, OpenTopoMap a satelitu bez registrace můžeš zapnout světlou mapu CARTO:

1. Otevři https://carto.com/basemaps/apikey/, zadej e-mail a požádej o klíč. Pro nekomerční
   použití je zdarma, nechce účet ani kartu.
2. Klíč z e-mailu vlož do souboru `.env` ve složce projektu jako
   `GARMIN_ROUTES_CARTO_KEY=tvůj-klíč` (soubor `.env` se nikam nenahrává).
3. Restartuj aplikaci. V přepínači map přibude „Světlá“.

## Testy

```bash
uv run pytest -q                                   # backend, zcela offline
uv run ruff check src tests
cd web && npm test && npx tsc -b                   # frontend
uv run python -m garmin_routes.tools.acceptance    # kritéria hotovosti z docs/ACCEPTANCE.md
```

## AI (volitelné)

Aplikace nemá žádné klíče a s poskytovateli modelů nemluví sama. Všechna volání jazykových modelů
jdou přes samostatnou místní bránu `ai_gate` na portu 8000, která drží klíče, řetěz modelů,
rozpočet a výchozí omezení na bezplatné modely. Brána je samostatný projekt a v tomhle repozitáři
není. Bez ní všechno ostatní funguje stejně, karty AI jen řeknou, že brána neodpovídá. Skryješ je
prázdnou proměnnou `GARMIN_ROUTES_AI_GATE_URL=` v prostředí nebo v `.env` (viz `.env.example`).

## Struktura projektu

```
src/garmin_routes/
  loops.py, edge_routing.py   plánovač okruhů (kandidáti, skóre, varianty, penalizace zatáček)
  extract.py, osm.py          mapová data: výřezy Geofabrik, dlaždice, Overpass, cache grafu
  elevation.py                dlaždice SRTM, stoupání a klesání
  learning/                   import běhů, přiřazení k mapě, události, metriky, úložiště, model
  ai/                         klient brány, hodnocení tras, shrnutí běhu, co smí model vidět
  api/                        aplikace FastAPI, routery, úlohy na pozadí, veřejný režim
web/src/                      aplikace v Reactu (plán, výsledky, trasy, nahrání, běh, naučené)
docs/ACCEPTANCE.md            kritéria hotovosti, každé svázané s testem
docs/REFERENCE.md             podrobné použití, volby a chování (anglicky)
```

## Jak vznikla

Patrik Pastor vymyslel nápad, sepsal zadání, rozhodoval o architektuře a podobě produktu a každou
etapu zkontroloval a převzal na skutečných bězích. Kód psali AI asistenti pro programování po
etapách, každá s testy a kritérii hotovosti: první etapy [Aider](https://aider.chat) s Gemini
(zadání etap jsou v `docs/history/prompts/`), pozdější [Claude Code](https://claude.com/claude-code).

## Data a licence

Mapová data © [přispěvatelé OpenStreetMap](https://www.openstreetmap.org/copyright), dostupná pod
licencí ODbL. Výšková data jsou ze SRTM přes otevřené Terrain Tiles na AWS.

Kód je pod [licencí MIT](LICENSE).
