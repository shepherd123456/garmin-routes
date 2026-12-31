# BACKLOG garmin_routes

Seřazená fronta (globální CLAUDE.md, oddíl „Trvalý chod“). Pořadí: chyby > co blokuje majitele nebo jinou
aplikaci > zadání > generalizace do knihoven > nezávislá kontrola > refaktorizace a testy.
Hotové se škrtá a přesouvá dolů; session si frontu doplňuje sama.

## Teď
1. **Ověřit stavbu mapy Slovenska do konce** (31. 12.: úloha padala na kódování konzole, opraveno db3fdc1;
   stav dlaždic zůstal „building“ po spadlém běhu). Zkontrolovat, že se stavba po dalším zadání dokončí a že
   uvízlý stav „building“ po pádu procesu web neukazuje donekonečna.
2. **Knihovny na aktuální tagy** (žádosti v SPOLUPRACE.md, `keep-alive\state\libs-last.txt`): app-kit,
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
