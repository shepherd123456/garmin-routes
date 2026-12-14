# Na potom

Úkoly z revize kódu ze 14. 12. 2026. Kdo je převezme, ať se řídí `CLAUDE.md`: žádné souřadnice,
místa ani běhy uživatele, žádná síť v testech.

Ve frontě API pracanta v ai_gate jsou body 1 až 4 a plánovač jako úkoly 11 až 15
(14. 12. 2026, `ai-gate agent add`, strop 2 až 5 USD za úkol).

## Z revize (zbývá)

1. **Seznam tras čte při každém dotazu všechny úlohy znovu.** `learning/registry.py`
   `sync_from_jobs` parsuje každý `routes.geojson` při každém `GET /api/routes` a nahrání běhu.
   Návrh: úlohy už zapsané v registru přeskočit dřív, než se parsují.
2. **„Doporučená“ trasa ve výsledcích se počítá vlastním vzorcem webu.** `web/src/pages/Results/utils.ts`
   nebere v úvahu požadovaný rozsah délky a může se rozcházet s plánovačem i s AI hodnocením.
   Návrh: pořadí posílat ze serveru.
3. **Zámek sestavení mapových dat nic nehlídá.** `api/routers/data.py` zámek vezme a pustí ještě
   před odesláním úlohy. Stačí to, co hlídá `ProcessJobRunner._active_countries`, takže zámek tu
   jde odstranit.
4. **Složka `prompts/`** je pracovní lešení z doby Aideru. Před zveřejněním ji přesunout do
   `docs/history/`, nebo k ní napsat krátké README.

## Plánovač tras (neudělané, limit)

Měření rychlosti a kvality okruhů (`src/garmin_routes/routing`). Nejdřív profilovat cProfile na
startu z olomouckého náměstí, pak měnit jen to, co ukáže profil. Výchozí stav:
- 8 km a 12 km, 3 profily, okruh 7,2 km: asi 27 s;
- otisk délek `[11.411, 8.5031, 7.9486, 7.9623, 12.6387, 7.5883, 12.3638, 12.4413, 8.154, 8.3657, 12.4323]`
  má zůstat stejný, nebo se změna musí obhájit čísly.

Odloženo také: nezávislá revize s Fable (až bude jasné, že týdenní limit stačí).
