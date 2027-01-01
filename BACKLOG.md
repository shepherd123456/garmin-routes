# BACKLOG garmin_routes

Seřazená fronta (globální CLAUDE.md, oddíl „Trvalý chod“). Pořadí: chyby > co blokuje majitele nebo jinou
aplikaci > zadání > generalizace do knihoven > nezávislá kontrola > refaktorizace a testy.
Hotové se škrtá a přesouvá dolů; session si frontu doplňuje sama.

## Teď
**STAV PŘI VYPNUTÍ 1. 1. 2027 (čti první).** Po zapnutí ověř server :8004 (1. 1. po startu neběžel), pak:
1. **gate-client v0.2.0 → v0.13.0** (správa 1. 1.: opravuje zakrývání citlivých údajů; skok je velký, nejdřív
   číst CHANGELOG knihovny, pak zvednout tag v `pyproject.toml`, `uv lock`, `uv sync --inexact --no-install-project`
   přes heavy.ps1, testy `tests/gate_support.py` a `test_no_own_ai.py`, celá sada). Hned po nasazení hranic.
2. **Trasy přes hranici: HOTOVO VE VĚTVI, čeká jen na celou sadu a nasazení (1. 1. se sada nedostala na řadu ve frontě heavy.ps1).** Větev
   `origin/wip/2027-01-01-borders` (proti hlavní větvi jen backend hranic a web na web-kit v0.8.0: věta o zemi a
   upozornění). Dvě slepé kontroly (Fable + Opus) proběhly a nálezy jsou opravené: bez znalosti hranic se úloha
   ukončí (kromě `rules.INNER_STATES`), přechod jen s výslovným `foot`, čára se protíná do 50 m od stanoviště,
   start se nepřichytí za hranici, jediná pěšina přes vnitřní hranici se běží tam a zpět, filtry okruh přes hranici
   nezahodí, cache hranic 30 dní. Skutečné zkoušky: Český Těšín 10 km → okruh do Polska 10,65 km; Vyšné Nemecké
   8 km → žádný přechod, věta proč. Zelené: borders, rule_sources, acceptance, loops, public_mode (101 testů),
   web 135 testů a tsc.
   **Další krok:** celá sada přes heavy.ps1, pak `git merge --squash origin/wip/2027-01-01-borders`, sestavit web
   (`heavy.ps1 -Cmd "cd /d C:\Users\ppast\Desktop\etc\garmin_routes\web && npm run build"`), commit, push, restart.
   Zbývá z kontrol (menší): „za hranicí“ se určuje podle propojení, ne strany čáry (cesta podél hranice může být
   mylně označená); rychlost u hranice (kopie grafu, až 190 hledání na délku, mapa z Overpass i u Ostravy);
   klíč cache mapy nerozlišuje zdroj (`extract.py`); `garmin-loops` bere jen mapu jedné země; rozbor běhu přes
   hranici (`learning/analysis.py`); Kypr do Schengenu asi 2027; Overpass private.coffee vrací 504 (30 s navíc).
3. **web-kit v0.23.0 (kód přepsaný, knihovna NEnainstalovaná):** z větve `origin/wip/2026-12-31` vzít `web/` (sloučit s větou o hranici), pak
   `heavy.ps1 -Cmd "cd /d C:\Users\ppast\Desktop\etc\garmin_routes\web && npm install && npx tsc -b && npm test && npm run build"`,
   zkontrolovat, že `package-lock.json` ukazuje na v0.23.0. Žádosti pro správce web-kit (zapsané 1. 1. v SPOLUPRACE.md):
   datum bez času v místním pásmu, `num` s nejvýše N desetinnými místy, vlastní text chyby 422 v `unwrap` a
   `uploadFile`, `formatDuration`, `FriendlyErrorCard`. Chybná čeština „Čeká na záznam: 3 tras“ v copy.ts opravit.
   Pozor: kopie `%TEMP%\claude\s\056642871832\scratchpad\kitcheck` má v `node_modules` junctiony do skutečného
   `web\node_modules`: nemazat rekurzivně přes odkazy (nejdřív `rmdir` junctionů).
4. Mapy Rakouska a Polska se nestavěly (správa 1. 1.: Rakousko první, jen když se celé stihne, asi 30 min): `heavy.ps1 -Big -MinFreeGB 4 -Cmd "uv run --no-sync python -m
   garmin_routes.tools.prebuild at pl"`; po stavbě smazat stažený výtah a nechat jen datum, velikost a součet
   (pokyn správy, zatím nenapsáno; `OsmTileStore.is_valid` dnes výtah potřebuje).

0. **Rychlost úlohy bez připravené mapy** (majitel 31. 12.: „nepřijatelně pomalé“). Rychlá cesta přes Overpass
   hotová (616e52f): 227 s místo 20+ min. Zbývá zkrátit: start pracovního procesu (24 s ve frontě: předehřát
   proces při startu serveru), výšky (115 s při prvním běhu v nové oblasti: stahovat souběžně s hledáním tras,
   nebo doplnit až po výsledku), obohacení zelení (32 s). Průběh psát česky („Overpass fallback…“ je anglicky).
0b. **Mapy předem** (majitel 31. 12., správa schválila disk): Rakousko a Polsko, jedna stavba po druhé přes
   `heavy.ps1 -Big -MinFreeGB 4`; stažený výtah po stavbě smazat a pro kontrolu aktuálnosti nechat jen datum,
   velikost a kontrolní součet. Německo ne, dokud se správa neozve. Slovensko se staví na pozadí.
1. **Ověřit stavbu mapy Slovenska do konce** (31. 12.: úloha padala na kódování konzole, opraveno db3fdc1;
   stav dlaždic zůstal „building“ po spadlém běhu). Zkontrolovat, že se stavba po dalším zadání dokončí a že
   uvízlý stav „building“ po pádu procesu web neukazuje donekonečna.
2. **Knihovny na aktuální tagy** (app-kit v0.28.0 má rychlé testy: návod na konci SPOLUPRACE.md, oddíl „app-kit v0.28.0: rychlé testy“; převzít jako první, testy jsou tu úzké hrdlo) (žádosti v SPOLUPRACE.md, `keep-alive\state\libs-last.txt`): app-kit,
   web-kit, gate-client, polite-fetch, devtool. Nahradit vlastní kód: `useJobProgress` → `useJobEvents`,
   `useThemeSync` → knihovní, `learning/store.py` PRAGMA → `app_kit.db.sqlite_connect`, `_now()` →
   `clock.now_iso()`, české skloňování počtů a formát data/čísel z web-kit, FakeFetcher z polite-fetch.
3. **`scope.yaml`** v kořeni (oddíl „Mantinely aplikací“ v SPOLUPRACE.md) a test citlivých dat; portál nás
   bez něj hlásí jako nepořádek.
4. **Otázky pro majitele na portál**: `keep-alive\state\decisions\garmin_routes.json` (bez poloh a tras).
5. **Hledání adres**: u výsledku z volnějšího dotazu říct „adresu jsme nenašli, tady je obec, start upřesni
   kliknutím do mapy“ (pole ve schématu + text ve webu). Zvážit druhý zdroj (Photon) pro překlepy.

## Potom
6. Nezávislá kontrola kódu (Fable podagent, jen kód): pravidla tras (`rules.py`, `route_check.py`, `loops.py`).
7. Záznam běhu majitele: doladit slevu značených tras, malé smyčky, rybníky (čeká na nahrání záznamu).
8. Tvůrčovství: podání výsledků (profil stoupání, příběh trasy z faktů bez poloh do modelu).
9. Rychlost plánovače: orientace geometrie jen u použitých hran (~5 s z 53 s).
10. `/api/health` přes `app_kit` s polem `status` (portál čte jen to), `GET /api/owner/pending`, bude-li co.

## Hotovo
- 31. 12.: pád úlohy na cp1250 konzoli (spinner stavby mapy) a hledání adresy s volnějším dotazem (db3fdc1).
