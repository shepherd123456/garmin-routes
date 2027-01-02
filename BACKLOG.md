# BACKLOG garmin_routes

Seřazená fronta (globální CLAUDE.md, oddíl „Trvalý chod“). Pořadí: chyby > co blokuje majitele nebo jinou
aplikaci > zadání > generalizace do knihoven > nezávislá kontrola > refaktorizace a testy.
Hotové se škrtá a přesouvá dolů; session si frontu doplňuje sama.

## Teď
**ROZPOČET LIMITU (správa 2. 1. 2027, pokyn majitele; platí do odvolání).** Před každým novým úkolem a při každém
probuzení smyčky přečti `C:\Users\ppast\keep-alive\state\usage-plan.json`. Je-li garmin_routes ve `working`, pracuj
naplno. Je-li v `paused`, dokonči rozdělaný krok, commitni, pushni a nový úkol ani podagenty nespouštěj (smyčku nech,
při probuzení jen přečti soubor). Pokyn majitele v záložce nebo odpověď v portálu má vždy přednost. Stavba map přes
heavy.ps1 tokeny nestojí a běžet smí i v `paused`. Modely: programování Opus, slepá kontrola Fable, mechanika Sonnet,
hledání Haiku. Celé znění: SPOLUPRACE.md, oddíl „Rozpočet týdenního limitu Claude Code“.

1. **Nasadit velkou dávku z 2. 1. 2027** (větev `work/backend-libs`: knihovny, web-kit v0.23.0, pravidla tras, hranice,
   plánovač). Dvě slepé kontroly, celá sada testů, pak main a restart.
2. **Mapy Polska a Německa** po nasazení (nový kód po stavbě smaže stažený výtah):
   `heavy.ps1 -Big -MinFreeGB 4 -WaitMin 600 -Cmd "uv run --no-sync python -m garmin_routes.tools.prebuild pl"`, pak zvlášť `de`.
   Stavba drží naše jediné zaručené místo v zámku: nepouštět ji, když čekají testy. Stav „building“ po zabitém běhu
   se teď pozná sám.
3. **Přestavět mapy Česka, Slovenska a Rakouska** (až bude klid): teprve pak na nich platí zákaz běhu po silnici pro
   motorová vozidla (`motorroad`), placené areály s `access=yes`/`foot=yes` a areály s vadným obrysem.
4. **Značka `slow`**: změřit sadu v klidu a označit jen skutečně pomalé testy (pod zátěží vycházelo přes 5 s 57 testů).

## Potom
5. Podání výsledků: výškový profil a krátký příběh trasy z faktů (rozpracováno ve větvi `work/results-story`).
6. Země startu při kliknutí do mapy: web posílá zemi z filtru hledání, ne zemi bodu. Bezpečnost hlídá server, ale
   popis „přes hranici do …“ může být obráceně.
7. „Obnovit data“ stahuje celý výtah i beze změny: porovnat uložené datum a součet se serverem Geofabriku.
8. Běh, který po nahrání čeká na potvrzení, jde potvrdit jen při nahrání: přidat potvrzení do stránky běhu, pak i
   `GET /api/owner/pending` pro portál.
9. Kypr do Schengenu asi 2027 (`rules.py`); Overpass private.coffee vrací 504 (asi 30 s navíc): přeměřit, případně
   vyřadit.
10. Čeká na správce web-kit (žádost v SPOLUPRACE.md): datum bez času, `num` s nejvýše N místy, text chyby 422,
   `formatDuration`, `FriendlyErrorCard`. Po vydání nahradit vlastní kód.
11. Záznam běhu majitele: doladit slevu značených tras, malé smyčky a rybníky (čeká na nahrání, úkol je v portálu).

Zavrženo: Photon jako druhý zdroj adres (posílal by adresu startu další službě; volnější dotaz a hláška stačí).

## Hotovo
- 2. 1. 2027: vlastní kód nahrazený knihovnami, `/api/health` s `status`, přerušená stavba mapy se pozná, výtah se po
  stavbě maže, průběh úloh česky, hláška u nepřesné adresy, nezávislá kontrola pravidel tras a její opravy (okruh kolem
  rybníka s jedním vstupem, uzavřené areály, středy mostů, start v oddělené síti), u hranice mapy obou zemí místo
  stahování, plánovač u hranice asi dvakrát rychlejší. Dřív hotové a v seznamu zapomenuté: `scope.yaml`, předehřátí
  procesu, souběžné výšky, portál, mapa Slovenska.
- 31. 12.: pád úlohy na cp1250 konzoli (spinner stavby mapy) a hledání adresy s volnějším dotazem (db3fdc1).
