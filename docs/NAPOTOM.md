# Na potom

Úkoly z revize kódu ze 14. 12. 2026. Kdo je převezme, ať se řídí `CLAUDE.md`: žádné souřadnice,
místa ani běhy uživatele, žádná síť v testech.

Od 18. 12. 2026 dělá změny kódu jen Claude Code; fronta API pracanta v ai_gate se pro tento
projekt nepoužívá (úkoly 11 až 15 byly zrušené dřív, viz níže).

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

Hotovo 18. 12.: malé smyčky se z okruhu vystřihnou, uzavřené a placené areály (ZOO) a zamčené
brány se do grafu nedostanou, most se s cestou pod ním spojí jen na koncích (AC-51 až AC-53,
pravidla v `docs/REFERENCE.md`). Dlaždice mapy mají formát v5, starší se jednou přestaví.

Zbývá k zvážení:
- Mezilehlé body plánovače se přichytávají na nejbližší uzel, i ve slepé ulici; odbočku pak
  vystřihne pravidlo malých smyček. Přichytávat rovnou na křižovatky by ušetřilo marné kandidáty.
- Náhradní cesta přes Overpass (bez staženého výřezu) pravidla areálů a úrovní nemá.
- Přechody přes silnice pro motorová vozidla (trunk) se nevyřazují: rozbor tras ze 14. 12.
  žádný takový přechod nenašel a vyřazení by zrušilo i legální přechody na semaforech.
