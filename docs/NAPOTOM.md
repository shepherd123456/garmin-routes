# Na potom

Úkoly z revize kódu ze 14. 12. 2026. Kdo je převezme, ať se řídí `CLAUDE.md`: žádné souřadnice,
místa ani běhy uživatele, žádná síť v testech.

Od 18. 12. 2026 dělá změny kódu jen Claude Code; fronta API pracanta v ai_gate se pro tento
projekt nepoužívá (úkoly 11 až 15 byly zrušené dřív, viz níže).

## Kde navázat (stav 20. 12. 2026 odpoledne)

- 20. 12. večer: app-kit v0.4.0 (zápis souborů a zámek `jsonfile`, `AppSettings`; složka dat zůstala
  `%LOCALAPPDATA%\garmin-routes\garmin-routes`). Minimalistický frontend (rozhodl majitel): stránky Návod
  a Moje trasy zrušené, jsou sbalené oddíly „Jak to funguje“ a „Dřívější trasy“ na Generovat
  (`?navod=1`, `?trasy=1`); Naučené a Data zůstávají v patičce. Odpověď product_search 20. 12.: veřejný režim zůstává u nás
  (do app-kit až o něj požádá druhý projekt, pak jen výměna importu); `rule_sources.py` nech beze změny, přijde
  `app_kit.authorities` s postupem převodu; Overpass klient je doménový a zůstává (HTTP už jde přes polite-fetch,
  aktuální verze knihovny v0.7.4). Nic nás neblokuje, zbývá jen záznam běhu od majitele.
- Večer 20. 12.: autority převedené na `app_kit.authorities` (app-kit v0.7.0): tvar záznamu, `check` v testu
  (`ROLES`: map = komunita, law = normy) a tabulka `docs/RULE_SOURCES.md` z knihovny; polite-fetch v0.7.4.

- Vše je commitnuté a pushnuté (eceea18), dlaždice ČR jsou ve formátu v7, server běží na 2242ace
  (poslední commit mění jen nastavení stahování, restart může počkat).
- Sdílené knihovny převedené: gate-client v0.2.0, devtool v0.1.2, web-kit v0.3.0 (komponenty, AppShell,
  StarRating), app-kit v0.1.1 (stránka, LocalOnly, spuštění, keep_awake), polite-fetch v0.7.2 (výšky,
  Geofabrik, Overpass; robots.txt vynechán jen u oficiálních zdrojů, `net.py`).
- Čeká na knihovny: nastavení a atomický zápis souborů (app-kit v0.2), autority (app-kit v0.2 nebo v0.3),
  veřejný režim (až ho bude chtít druhý projekt). FriendlyErrorCard zůstává u nás.
- Čeká na majitele: odběhnout novou trasu a nahrát záznam; podle něj doladit pravidla (sleva
  značených tras, malé smyčky, rybníky).
- Pravidlo: mechanickou práci s jasným zadáním dávat podagentovi Sonnet, selže-li dvakrát, Opus.

## Z revize (zbývá)

1. ~~Seznam tras čte při každém dotazu všechny úlohy znovu.~~ Hotovo: známé úlohy se přeskočí a úlohy
   z veřejného režimu (soubor `public` ve složce úlohy) se do registru nedostanou. Úkol 11 zrušen.
2. ~~„Doporučená“ trasa se počítá vlastním vzorcem webu.~~ Hotovo: plánovač u každého profilu
   označí svůj nejlépe hodnocený okruh (`recommended`), web vzorec použije jen u starších úloh. Úkol 13 zrušen.
3. ~~Zámek sestavení mapových dat nic nehlídá.~~ Nebyla to chyba: zámek zjišťuje, jestli dlaždice
   právě nestaví nebo nečte jiný proces. Vysvětleno komentářem v kódu, úkol 12 ve frontě zrušen.
4. ~~Složka `prompts/`~~ Hotovo: přesunuta do `docs/history/prompts/` s README. Úkol 14 zrušen.

## Plánovač tras

14. 12. 2026: profil (cProfile, 3 profily, 8 a 12 km) ukázal, že kromě hledání cest (Dijkstra, asi třetina
času) se pro každý profil znovu rozebíraly značky všech hran. Teď se rozeberou jednou pro oblast
a ceny pro profil se počítají vektorově, bit po bitu stejně (test `test_vectorised_edge_costs_...`).
Čas procesoru 66 s → 53 s, délky okruhů beze změny. Úkol 15 ve frontě zrušen.

Zbývá k zvážení: orientace geometrie hran (asi 5 s na první profil) by se dala odložit jen na hrany,
které se opravdu použijí; samotné hledání cest je scipy.

Odloženo také: nezávislá revize s Fable (až bude jasné, že týdenní limit stačí).

## Tvar trasy (požadavek majitele 16. 12. 2026)

Hotovo 18. 12. (druhá, přepracovaná verze): pravidla jsou v jedné tabulce (`rules.py`), dlaždice
nesou jen syrová data (formát v6, starší se jednou přestaví), hotový okruh posuzuje nezávislý
kontrolor (`route_check.py`). Uzavřené a placené areály, zamčené brány, skok mezi úrovněmi u
mostu a přechod dálnice v úrovni jsou vyloučené; malé smyčky se poznají podle tvaru stopy a
okruh s nimi se nabídne jen z nouze a s počtem (AC-51 až AC-53, pravidla v `docs/REFERENCE.md`).

Zbývá k zvážení:
- Majitel 18. 12.: přebíhat se dá všechno kromě dálnice, auta si hlídá sám. Trunk (silnice pro
  motorová vozidla) se proto přebíhá kdekoli; dálnice a její nájezdy dál jen mostem, podchodem
  nebo na zakresleném přechodu. Dlaždice před pravidly v2 nerozlišují nájezd na dálnici a na
  trunk (oba se přecházejí jen na přechodu), po příští přestavbě mapy už ano.
- Majitel 18. 12.: okruh kolem něčeho rozeznatelného (rybník) nevadí, vadí malé smyčky po
  pěšinách (v parku), kde není poznat odchozí a příchozí cesta. Hotovo 19. 12.: kolečko kolem
  rybníka nebo jezera (voda kryje aspoň 30 % plochy uvnitř) se za malou smyčku nepočítá.
- Hotovo 19. 12.: cesty značených turistických tras (KČT, v OSM relace route=hiking) jsou
  v profilu příroda o 20 % a ve smíšeném o 10 % levnější. Dlaždice formátu v7.
- ~~Náhradní cesta přes Overpass pravidla areálů, úrovní a dálnic nemá.~~ Hotovo 19. 12.: stáhne
  syrová data OSM a čte je stejně jako stažený výřez, platí tedy stejná pravidla.
- Naučená místa a starší plány drží čísla uzlů; uzel pod mostem má teď vlastní (záporné) číslo,
  naučené místo se dohledá podle souřadnic.
- Zákaz otočit se na mezilehlém bodě se neosvědčil (nutí kolečko kolem bloku tam, kde by stačil
  výběžek, který se stejně vystřihne), proto v plánovači není.

