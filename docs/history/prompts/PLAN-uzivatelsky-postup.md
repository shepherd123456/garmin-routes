# Plán: od hodinek do aplikace pro uživatele, který se v technice nevyzná

## 1. Kde je frontend?
Fáze 06 (hotová) je **jen backend**: endpointy `/api/runs` a příkaz `garmin-tools learn`. Obrazovky
pro nahrání běhu, otázky k událostem a "Co se naučilo" zatím neexistují. Jsou v zadání
**fáze 10** (`10-frontend-flow.md`), která se dělá až po backendových fázích 07, 08 a 09, protože
potřebuje jejich endpointy (`/api/routes`, potvrzení trasy, naučené položky).

## 2. Cesta uživatele (cílový stav)
| # | Co uživatel udělá | Kde | Kdo to zajišťuje |
|---|---|---|---|
| 0 | Dvakrát klikne na **Instalovat.bat**, pak na ikonu **Garmin trasy** na ploše | Windows | fáze 13 (nová) |
| 1 | Vygeneruje trasu, vidí její název a kód | aplikace, Generovat | hotovo + fáze 07 |
| 2 | Klikne **Poběžím tuto trasu**, GPX se stáhne, pošle ho do hodinek, doběhne | aplikace, hodinky | fáze 07 + 10 |
| 3 | Po doběhu otevře **Jak ho získám? Návod krok za krokem** | aplikace, Nahrát běh | fáze 10b (nová) |
| 4 | Na connect.garmin.com: Aktivity, běh, ozubené kolečko, **Exportovat originál** (stáhne se ZIP) | prohlížeč | návod ve fázi 10b |
| 5 | Přetáhne ZIP do rámečku, **nerozbaluje** ho | aplikace, Nahrát běh | fáze 08 + 10 |
| 6 | Aplikace sama pozná trasu ("Poznal jsem: ... Ano, to je ona") a analyzuje | aplikace | fáze 08 + 10 |
| 7 | Odpoví na pár otázek ("Semafor? Přechod? Jen jsem se zastavil?") jedním klepnutím | aplikace, průvodce | fáze 10 |
| 8 | Příště aplikace trasu vylepší a ukáže, co se naučila | Co se naučilo | fáze 09 + 10 |

Ověřený postup z hodinek (Garmin Connect web): Aktivity, klik na název běhu, ozubené kolečko vpravo
nahoře, **Exportovat originál**; stáhne se ZIP se souborem `.fit`, jde to jen po jednom běhu a
mobilní aplikace to neumí (v telefonu jen webová verze v prohlížeči). Fáze 08 ZIP rozbaluje sama.

## 3. Co v zadáních chybělo a co jsem přidal
1. **Návod jako samostatná stránka**, ne sbalený odstavec: `10b-beginner-guide.md`
   (stránka /guide, tlačítko "Otevřít Garmin Connect", varianta pro telefon, USB, "Co když...",
   přívětivé chyby místo JSON, proužek "4 kroky" na začátku).
2. **Spuštění jedním klikem**: `13-launcher.md` (Instalovat.bat, Spustit.bat, zástupce na ploše,
   kontrola uv a Node, otevření prohlížeče). Bez toho by uživatel potřeboval dvě okna terminálu a
   `npm run dev`. Backend už frontend z `web/dist` servíruje, takže stačí jeden proces.
3. **Oprava tabulky `run-stage.ps1`**: fáze 08 upravuje `routers/runs.py`, `run_schemas.py`,
   `worker.py` a `tests/test_learning.py` (z fáze 06), fáze 07 přidává migraci do `learning/store.py`;
   obojí chybělo v seznamu souborů k úpravě. Nový `run-stage.ps1` to má a zná fáze `10b-beginner-guide`
   a `13-launcher`.

## 3a. Vědomě nedělám (a proč)
- **Automatické stahování z Garmin Connect** (přihlášení heslem): neoficiální, Garmin to blokuje,
  dvoufázové ověření, riziko zablokování účtu. Případně později přes Strava API (oficiální OAuth).
- **Nahrání rovnou z telefonu**: aplikace běží na počítači. Řešení je v návodu (export na počítači,
  nebo soubor z telefonu poslat do počítače). Přímé nahrání by chtělo sdílení v síti nebo tunel.

## 4. Pořadí práce a odhad (limit Hydrogenu 20 požadavků denně, fáze stojí 2 až 6)
1. **Den 1:** 07-registry-naming, 08-upload-matching.
2. **Den 2:** 09-learn-planner a testy.
3. **Den 3:** 10-frontend-flow po částech (viz níže).
4. **Den 4:** 10b-beginner-guide, 13-launcher.
5. **Den 5:** první reálný běh a přestavba dlaždic (`C` z původního postupu), zkouška
   s `fake_run.py`, potom skutečný běh. Volitelně 11 a 12.

**Fázi 10 spouštěj po částech**, je velká (6 bodů) a Aider může narazit na limit výstupu:
```
powershell -ExecutionPolicy Bypass -File .\prompts\run-stage.ps1 -Stage 10-frontend-flow -Interactive
```
a postupně posílej: `Implement ONLY items 1 and 5 of the task.`, pak `ONLY item 2.`, pak `ONLY item 3`,
pak `ONLY items 4 and 6`. Po každé části `cd web`, `npm run build`, `npm test`, commit.

## 5. Zkouška "blbuvzdornosti" před tím, než to dostane někdo jiný
Dej aplikaci člověku, který ji nikdy neviděl, a mlč. Měl by sám zvládnout: spustit, vygenerovat trasu,
najít návod, stáhnout ZIP z Garminu, nahrát ho a odpovědět na otázky. Kde zaváhá, tam chybí text.
Všechny texty jsou ve `web/src/lib/copy.ts` a `guideCopy.ts`, takže se opravují na jednom místě.

## 6. Na co si dát pozor
- Texty Garmin Connect ("Exportovat originál", ozubené kolečko) se mění. Při změně uprav jen `guideCopy.ts`.
- Název složky na hodinkách při USB (`GARMIN/Activity`) jsem neověřil pro všechny modely, v návodu je
  proto formulace "může se lišit" a hlavní postup je přes Garmin Connect.
- Po fázi 07 se formát dlaždic zvedne znovu, první reálný běh pak potrvá asi 20 minut (jednou).
