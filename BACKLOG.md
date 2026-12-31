# BACKLOG garmin_routes

Seřazená fronta (globální CLAUDE.md, oddíl „Trvalý chod“). Pořadí: chyby > co blokuje majitele nebo jinou
aplikaci > zadání > generalizace do knihoven > nezávislá kontrola > refaktorizace a testy.
Hotové se škrtá a přesouvá dolů; session si frontu doplňuje sama.

## Teď
**STAV PŘI VYPNUTÍ 31. 12. 2026 (čti první).** Pracovní složka je čistá hlavní větev. Rozdělaná práce je ve větvi
`origin/wip/2026-12-31` (jeden commit 6f9fdcc nad hlavní větví). Postup po zapnutí:
1. `restart-server.ps1 -Name garmin_routes` (nasadí c5623d1 rychlejší start úlohy a 490045d pojistku stavby map).
2. **Trasy přes hranici (backend, hotový kód, vlastní testy zelené: test_borders 34, rule_sources, acceptance,
   route_shape, terrain; celá sada NEběžela; navíc 31. 12. prošlo test_loops, test_api_runner, test_learn_planner, test_public_mode: 107 testů):** `git merge --squash origin/wip/2026-12-31` jen pro `src/ tests/ docs/`
   (web zvlášť, bod 3), celá sada přes heavy.ps1, pak DVĚ slepé kontroly (Fable + Opus) `borders.py`, nové části
   `loops.py` a `route_check.py`. Před nasazením opravit známé díry: (a) pravidlo 50 m měří vzdálenost cesty od
   kontrolního bodu, ne místo, kde cesta protíná čáru: omezit i vzdálenost bodu od průsečíku; (b) když dotaz na
   hranice selže a mapa jde z Overpass, graf není filtrovaný: úlohu u vnější hranice raději ukončit chybou nebo
   vyřadit vše za čárou naslepo; (c) chybějící `foot` u přechodu se bere jako průchozí: přechody u majitelova
   startu ověřit ručně na webu (otevírací doba, pěší). Pak jedna skutečná úloha „co nejdál“ u vnitřní hranice.
   Zbývá: web ukáže `crosses_border` a `warnings` (+ `npm run gen:api`), `GARMIN_ROUTES_BORDERS` do `.env.example`,
   rozbor běhu přes hranici (`learning/analysis.py` čte dlaždice jedné země), slučování dlaždic dvou zemí místo
   Overpass, seznam Schengenu (29 států k 27. 5. 2025; Kypr míří na 2027).
   **Upřesnění majitele 31. 12. 17:27:** start do 15 km od hranice (reálně 5–12 km) = „co nejdál“ MUSÍ nabídnout
   přeshraniční okruh, po čemkoli, co je v mapě (les, pole, pěšina; zpevněná jen přednost). Platí pro VNITŘNÍ
   hranice Schengenu: tam hláška „nejde“ jen když přes hranici v dosahu nevede žádná cesta v mapě; hledání bodů
   obratu za hranicí tomu přizpůsobit (dosah podle délky, ne jen směry). VNĚJŠÍ hranice (Ukrajina) mimo přechod
   session odmítla a majiteli to řekla (nelegální přechod hlídané hranice, nebezpečí): pravidlo se neuvolňuje.
3. **web-kit v0.23.0 (kód přepsaný, knihovna NEnainstalovaná):** z větve vzít `web/`, pak
   `heavy.ps1 -Cmd "cd /d C:\Users\ppast\Desktop\etc\garmin_routes\web && npm install && npx tsc -b && npm test && npm run build"`,
   zkontrolovat, že `package-lock.json` ukazuje na v0.23.0. Žádosti pro správce web-kit (zapsat do SPOLUPRACE.md):
   datum bez času v místním pásmu, `num` s nejvýše N desetinnými místy, vlastní text chyby 422 v `unwrap` a
   `uploadFile`, `formatDuration`, `FriendlyErrorCard`. Chybná čeština „Čeká na záznam: 3 tras“ v copy.ts opravit.
   Pozor: kopie `%TEMP%\claude\s\056642871832\scratchpad\kitcheck` má v `node_modules` junctiony do skutečného
   `web\node_modules`: nemazat rekurzivně přes odkazy (nejdřív `rmdir` junctionů).
4. Mapy Rakouska a Polska se nestavěly: `heavy.ps1 -Big -MinFreeGB 4 -Cmd "uv run --no-sync python -m
   garmin_routes.tools.prebuild at pl"`; po stavbě smazat stažený výtah a nechat jen datum, velikost a součet
   (pokyn správy, zatím nenapsáno; `OsmTileStore.is_valid` dnes výtah potřebuje).

00. **Trasa přes hranici v profilu „co nejdál“** (majitel 31. 12.): aspoň jeden okruh vede do sousední země a
   zpět (ideálně po zpevněné cestě). Návrh: (1) čára hranice z OSM (`boundary=administrative`, `admin_level=2`)
   pro okolí startu přes Overpass, uložená v cache; (2) graf přes obě strany (dlaždice obou zemí, nebo okolí z
   Overpass, když sousední země dlaždice nemá); (3) pravidlo s autoritou (Schengenský hraniční kodex, ověřit na
   webu): vnitřní hranice Schengenu se smí přejít kdekoli, VNĚJŠÍ (např. Slovensko–Ukrajina) jen na hraničním
   přechodu (`barrier=border_control`), jinak se hrany přes čáru vyřadí; (4) „co nejdál“: body obratu za hranicí,
   příznak `crosses_border` a země v popisu trasy, výběr zaručí aspoň jeden takový okruh, když existuje;
   (5) testy na smyšlené hranici, AC a REFERENCE. Druhý názor na návrh od Fable před psaním.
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
