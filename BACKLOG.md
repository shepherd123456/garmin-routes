# BACKLOG garmin_routes

Fronta podle globálního CLAUDE.md, oddíl „Trvalý chod“ bod 1 (2. 1. 2027): dělají se jen položky schválené rozhodčím
fronty (podagent na Fable, jeden běh na celou frontu). Vlastní nápad jde nejdřív k němu. Žádný běh nad hodinu.
Před novým úkolem přečti `C:\Users\ppast\keep-alive\state\usage-plan.json`; v `paused` nový úkol nezačínej.

## Kdy je aplikace dokončená
Sepsal rozhodčí fronty 2. 1. 2027 podle zadání (docs/ACCEPTANCE.md, CLAUDE.md) a pokynů majitele z 31. 12. 2026 a
2. 1. 2027. Aplikace je k tomu, aby majitel měl na hodinkách okruhy tam, kde skutečně běhá. Kritéria session nemění
ani nepřidává; mění je jen nový pokyn majitele. Jsou-li splněná všechna, session ohlásí správě „aplikace dokončená“
s důkazem ke každému bodu a končí.

1. **Majitel běhá po trasách z aplikace.** Aspoň tři nahrané záznamy běhu aplikace přiřadí k okruhu, který sama
   vygenerovala, a majitel je ohodnotil. (Počet tři je úsudek rozhodčího.)
   Důkaz: výpis počtu takových běhů z úložiště učení (jen počet a data, bez souřadnic a názvů míst).
2. **Na první trasu majitel nečeká déle než 10 minut.** Platí pro start v Česku, na Slovensku a v Rakousku, i když
   okolí startu zasahuje do dvou zemí, a platí při plně vytíženém počítači. (Majitel: přes 20 minut je
   „nepřijatelně pomalé“; hranice 10 minut je úsudek rozhodčího s rezervou.)
   Důkaz: časy od odeslání po výsledky ze `status.json` dvou skutečných úloh pod zátěží, jedné uvnitř země a jedné
   u hranice.
3. **Od hranice dostane majitel okruh do sousední země a zpět.** Je-li vnitřní hranice Schengenu v dosahu, nabídne
   profil „co nejdál“ aspoň jeden takový okruh a pojmenuje správnou zemi, i když majitel start zadal kliknutím do mapy.
   Důkaz: výsledek jedné skutečné úlohy u hranice se startem zadaným kliknutím a
   `tests/test_borders.py::test_far_offers_a_loop_over_an_internal_border`.
4. **Tam, kde majitel běhá, se nečeká ani v cizině.** Z každého startu, který majitel už použil, včetně území za
   hranicí v dosahu, vznikne další trasa bez stahování mapy. Z nového startu v zemi bez připravené mapy má první
   trasu do 10 minut. Mapy celého Polska a Německa se kvůli tomu nestaví.
   Důkaz: příkaz, který vypíše použité starty a u každého „připraveno“ (nula chybějících; bez souřadnic a názvů míst),
   a čas ze `status.json` jedné úlohy z nového startu bez mapy země.
5. **Nabídnutá trasa nevede tam, kam běžec nesmí.** Žádný okruh nabídnutý v Česku, na Slovensku a v Rakousku nevede
   po silnici pro motorová vozidla, přes placený areál ani přes uzavřený areál.
   Důkaz: nezávislá kontrola tras (`route_check.py`) nad výsledky skutečných úloh, aspoň jedné v každé z těchto zemí,
   spočítaných z map postavených po commitu, který tato pravidla přidal: nula porušení.
6. **Každý nahraný běh může majitel potvrdit, kdy chce.** Běh čekající na potvrzení jde potvrdit i později na stránce
   běhu a portál majiteli ukáže, kolik jich čeká.
   Důkaz: majitel (nebo test stránky běhu) potvrdí čekající běh mimo nahrání a `GET /api/owner/pending` na běžícím
   serveru pak vrátí nulu.
7. **Majitel otevře aplikaci a dostane to, co je hotové.** Server na portu 8004 běží z HEAD větve main včetně
   sestaveného webu a `uv run python -m garmin_routes.tools.acceptance` vypíše HOTOVO.
   Důkaz: hash commitu, odpověď `/api/health`, výpis příkazu.

## Schváleno (rozhodčí 2. 1. 2027, v tomto pořadí)
1. **Rychlost u hranice** (kritéria 2 a 3; chyba v nasazené verzi: příprava mapy ze dvou zemí přes 25 minut pod zátěží).
   Hned náhradní cesta přes Overpass, najít pomalý krok, hromadný výpočet zeleně (větev `work/map-speed`). Konec: skutečná
   úloha u hranice pod zátěží do 10 minut.
2. **Dávka knihoven** (7): app-kit v0.30.0, polite-fetch v0.30.1, web-kit v0.25.0, devtool v0.6.0 (pak jednou
   `devtool privacy install`). Jen zvednout tagy, testy, sestavit web, restart.
3. **Země startu podle bodu, ne podle filtru hledání** (3; větev `work/owner-flow`).
4. **Potvrzení běhu na jeho stránce a `GET /api/owner/pending`** (6; větev `work/owner-flow`).
5. **Přestavba map Česka, pak Slovenska a Rakouska** (5): po jedné, v klidu, stop po 60 minutách. Nejdřív ověřit, že stará
   mapa slouží, dokud nová není celá. Když Česko dvakrát nestihne 60 minut, vrátit rozhodčímu zrychlení stavby.
   Verzi dlaždic do té doby nezvedat (`runner.py` by starou mapu přeskočil).
6. **Okolí použitých startů předem** (4), po bodu 1: jeden běh na pozadí na start, i za hranicí, uložený, po změně
   `RULES_VERSION` znovu; příkaz, který vypíše chybějící.
7. **Nález kontroly výškového profilu a příběhu trasy**: jen skutečné chyby, nejvýš dvě kola.

## Odloženo (rozhodčí; nedělá se)
- Mapy celého Polska a Německa (majitel 2. 1.: starým postupem ne; nahrazuje bod 6).
- „Obnovit data“ bez stahování nezměněného výtahu (jen když už je hotové). Značka `slow`. Kypr v Schengenu (až přistoupí)
  a server Overpass s 504. Náhrada vlastního formátování částmi web-kit. Zrychlení stavby celé země (jen když bod 5
  nestihne 60 minut).

## Čeká na majitele
- Kritérium 1: odběhnout trasy a nahrát záznamy (úkol je v portálu). Podle nich doladit slevu značených tras, malé smyčky
  a rybníky.

Zavrženo: Photon jako druhý zdroj adres (posílal by adresu startu další službě; volnější dotaz a hláška stačí).

## Hotovo
- 2. 1. 2027: výškový profil spojený s mapou, povrch a krátký příběh trasy (bez AI); asfaltová pěšina se nepočítá jako
  nezpevněná; na telefonu nic nezakrývá trasu.
- 2. 1. 2027: nasazena dávka 5df70ae (760 testů); mapa Rakouska.
- 2. 1. 2027: vlastní kód nahrazený knihovnami, `/api/health` s `status`, přerušená stavba mapy se pozná, výtah se po
  stavbě maže, průběh úloh česky, hláška u nepřesné adresy, nezávislá kontrola pravidel tras a její opravy (okruh kolem
  rybníka s jedním vstupem, uzavřené areály, středy mostů, start v oddělené síti), u hranice mapy obou zemí místo
  stahování, plánovač u hranice asi dvakrát rychlejší. Dřív hotové a v seznamu zapomenuté: `scope.yaml`, předehřátí
  procesu, souběžné výšky, portál, mapa Slovenska.
- 31. 12.: pád úlohy na cp1250 konzoli (spinner stavby mapy) a hledání adresy s volnějším dotazem (db3fdc1).
