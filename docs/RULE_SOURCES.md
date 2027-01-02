# Zdroje pravidel tras

Vygenerováno z `src/garmin_routes/rule_sources.py` (`uv run python -m garmin_routes.rule_sources`). Pravidlo bez zdroje je **vlastní úsudek**.

## Pravidla

| Pravidlo | Zdroj | Poznámka |
|---|---|---|
| `rules.FOOT_ALLOWED` | [OSM Wiki: Key:foot](https://wiki.openstreetmap.org/wiki/Key:foot), [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | Hodnoty foot, které chodce výslovně pouštějí; foot má přednost před access. |
| `rules.FOOT_CLOSED` | [OSM Wiki: Key:foot](https://wiki.openstreetmap.org/wiki/Key:foot) | foot=no a foot=private chodce nepouští. |
| `rules.ACCESS_CLOSED` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | access=no, private, permit (jen s povolením) a military nikoho nepouští. |
| `rules.ACCESS_RESTRICTED` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | customers a delivery: jen zákazníci a zásobování. Že je to jen dražší a ne zakázané, je náš úsudek: chodce tam obvykle nikdo nevyhodí. |
| `rules.NON_WALKABLE_HIGHWAYS` | [Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35 odst. 1 a § 38](https://www.zakonyprolidi.cz/cs/2000-361#p35), [OSM Wiki: Cs:Key:highway](https://wiki.openstreetmap.org/wiki/Cs:Key:highway), [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Po dálnici a silnici pro motorová vozidla (motorway, trunk a jejich nájezdy) chodit zakazuje zákon; raceway je závodní dráha; proposed, construction, abandoned a razed jsou cesty mimo provoz (náš výklad). |
| `rules.MOTOR_ROADS` | [Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35 odst. 1 a § 38](https://www.zakonyprolidi.cz/cs/2000-361#p35), [OSM Wiki: Cs:Key:highway](https://wiki.openstreetmap.org/wiki/Cs:Key:highway) | Silnice, které chodec nesmí přejít v úrovni ani po nich jít. |
| `rules.MOTOR_LINKS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Nájezdy a sjezdy (motorway_link, trunk_link). |
| `rules.CROSSABLE_MOTOR_KINDS` | [Rozhodnutí majitele (18. 12. 2026)](docs/NAPOTOM.md) | Trunk a jeho nájezdy smí trasa přeběhnout kdekoli (rozhodl majitel), podél nich nevede. Zákon (§ 35 zák. 361/2000 Sb.) chodce na silnici pro motorová vozidla nepouští; riziko nese běžec. Dálnici nikdy. |
| `rules.SLIP_ROAD_CROSSING_NEAR_M` | [Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35 odst. 1 a § 38](https://www.zakonyprolidi.cz/cs/2000-361#p35) | Nájezd na dálnici je součást dálnice a vstup na ni zákon zakazuje. Kde mapa u nájezdu ukazuje přechod nebo semafor (do 40 m), bereme ho jako přechod: obojí je náš úsudek. |
| `rules.RESTRICTED_COST_FACTOR` | **vlastní úsudek** | Čtyřnásobná cena: okruh tudy vede, jen když jinudy nejde. |
| `rules.CLOSED_TOURISM` | [OSM Wiki: Tag:tourism=zoo](https://wiki.openstreetmap.org/wiki/Tag:tourism%3Dzoo), [OSM Wiki: Tag:tourism=theme_park](https://wiki.openstreetmap.org/wiki/Tag:tourism%3Dtheme_park), [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee), [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | ZOO, zábavní park a akvárium jsou uzavřené, pokud nemají fee=no nebo veřejný přístup. Placený vstup do ZOO je požadavek majitele; akvárium jsme přidali sami. |
| `rules.CLOSED_LEISURE` | [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee), [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | Aquapark: placený vstup. |
| `rules.CLOSED_LANDUSE` | [OSM Wiki: Tag:landuse=military](https://wiki.openstreetmap.org/wiki/Tag:landuse%3Dmilitary) | Vojenský prostor je nepřístupný. |
| `rules.PLACE_TOURISM` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access), [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee) | Atrakce a muzea: uzavřené jen s fee=yes nebo soukromým přístupem. Výběr druhů je náš. |
| `rules.PLACE_LEISURE` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access), [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee) | Zahrady, sportoviště, koupaliště ...: uzavřené jen s fee=yes nebo soukromým přístupem. Výběr druhů je náš. |
| `rules.PLACE_LANDUSE` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | Průmysl, stavby, železnice, lomy, zahrádky: uzavřené s access=private\|no. Lesy, louky a chráněná území ne, tam access míří na vozidla (náš úsudek). |
| `rules.NEVER_AREA_AMENITY` | **vlastní úsudek** | Parkoviště nikdy: jejich fee a access platí pro auta, ne pro chodce. |
| `rules.PUBLIC_STREETS` | **vlastní úsudek** | Obrys areálu bývá kreslen středem ulice kolem něj; veřejnou ulici (residential a výše) proto areál nikdy neuzavře. |
| `rules.AREA_INSIDE_SHARE` | **vlastní úsudek** | Cesta je v areálu, když v něm leží víc než polovina její délky. |
| `rules.AREA_INSET_M` | **vlastní úsudek** | Obrys se zmenší o 5 m, aby cesta podél plotu nebyla uvnitř. |
| `rules.BLOCKING_BARRIERS` | [OSM Wiki: Key:barrier](https://wiki.openstreetmap.org/wiki/Key:barrier), [OSM Wiki: Key:locked](https://wiki.openstreetmap.org/wiki/Key:locked), [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | Brány, turnikety, vchody, zdi a ploty zastaví chodce, když jsou zamčené, placené nebo access/foot říká ne. Závory (lift_gate) a sloupky (bollard) zastaví jen auta. |
| `rules.LEVEL_CONNECTORS` | [OSM Wiki: Tag:highway=steps](https://wiki.openstreetmap.org/wiki/Tag:highway%3Dsteps), [OSM Wiki: Key:layer](https://wiki.openstreetmap.org/wiki/Key:layer) | Schody a výtahy spojují úrovně kdekoli. |
| `rules.GROUND_BRIDGES` | [OSM Wiki: Key:bridge](https://wiki.openstreetmap.org/wiki/Key:bridge) | bridge=boardwalk je lávka v úrovni terénu, ne most nad něčím. |
| `rules.GROUND_TUNNELS` | [OSM Wiki: Key:tunnel](https://wiki.openstreetmap.org/wiki/Key:tunnel) | building_passage (průchod domem), culvert, covered a flooded jsou v úrovni terénu. |
| `rules.MAX_LEVEL` | [OSM Wiki: Key:layer](https://wiki.openstreetmap.org/wiki/Key:layer) | layer má smysl od -5 do 5; větší hodnoty jsou chyby mapy a ořežou se. |
| `rules.THROUGH_MAX_COS` | **vlastní úsudek** | Dva kusy mostu se v uzlu navazují (uzel je uprostřed mostu), když z něj vedou aspoň o 120° od sebe; ostřejší úhel znamená dva mosty z jednoho předmostí. |
| `rules.WATER_LOOP_SHARE` | [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | Malé kolečko kolem rybníka nevadí, běžec ho pozná. Že voda musí krýt aspoň 30 % plochy uvnitř kolečka, je náš úsudek. |
| `rules.WATER_NATURAL` | [OSM Wiki: Tag:natural=water](https://wiki.openstreetmap.org/wiki/Tag:natural%3Dwater) | Stojatá voda, kterou běžec pozná ze břehu. |
| `rules.WATER_LANDUSE` | [OSM Wiki: Key:water](https://wiki.openstreetmap.org/wiki/Key:water) | Nádrže (reservoir, basin) jsou také stojatá voda; výběr je náš. |
| `rules.FLOWING_WATER` | [OSM Wiki: Key:water](https://wiki.openstreetmap.org/wiki/Key:water) | Řeky, potoky a kanály nejsou rybník: kolečko přes dva mosty se kolem vody nepočítá (náš úsudek). |
| `rules.TRAIL_ROUTES` | [OSM Wiki: Tag:route=hiking](https://wiki.openstreetmap.org/wiki/Tag:route%3Dhiking), [Klub českých turistů (KČT)](https://www.kct.cz/) | Značené pěší trasy jsou relace route=hiking a route=foot; v Česku je značí KČT. |
| `rules.SCHENGEN_STATES` | [Nařízení (EU) 2016/399 (Schengenský hraniční kodex), čl. 22](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0399), [Evropská unie: země EU (údaj „Schengen area member since“)](https://european-union.europa.eu/principles-countries-history/eu-countries_en), [Evropská komise: Schengen area](https://home-affairs.ec.europa.eu/policies/schengen/schengen-area_en) | Mezi dvěma z těchto států se hranice smí přejít kdekoli. Jiná nebo neznámá země znamená vnější hranici (náš opatrný výklad, i pro Monako, San Marino a Vatikán). |
| `rules.INNER_STATES` | [Evropská unie: země EU (údaj „Schengen area member since“)](https://european-union.europa.eu/principles-countries-history/eu-countries_en), [Evropská komise: Schengen area](https://home-affairs.ec.europa.eu/policies/schengen/schengen-area_en) | Státy, které na souši sousedí jen se zeměmi Schengenu (náš výběr ze seznamu). Jen tady smí plánování pokračovat, když se poloha hranic nedá zjistit. |
| `rules.BORDER_CONTROL_BARRIERS` | [Nařízení (EU) 2016/399 (Schengenský hraniční kodex), čl. 5](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0399), [OSM Wiki: Tag:barrier=border_control](https://wiki.openstreetmap.org/wiki/Tag:barrier%3Dborder_control) | Vnější hranice jen na hraničním přechodu, u kterého mapa výslovně povoluje chodce (foot). Přechod bez údaje je zavřený. Provozní dobu ani doklady aplikace nehlídá. |
| `rules.BORDER_CONTROL_NEAR_M` | **vlastní úsudek** | Hranici smí cesta protnout jen do 50 m od stanoviště přechodu v mapě. |
| `route_check.SMALL_LOOP_MIN_M` | [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | Malá smyčka je kolečko kratší než 1 km. Hranice 1 km je náš úsudek k požadavku majitele. |
| `route_check.SMALL_LOOP_SHARE` | [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | Tenká smyčka (tam a zpět podél téže ulice) do čtvrtiny okruhu je chyba. Čtvrtina je náš úsudek. |
| `route_check.THIN_ROUNDNESS` | **vlastní úsudek** | Tenká smyčka: kruhovitost 4πA/L² pod 0,2 (kruh má 1, čtverec 0,79). |
| `route_check.SELF_NEAR_M` | **vlastní úsudek** | Stopa se vrací k sobě, když je do 25 m od místa, kudy už vedla (šířka ulice). |
| `route_check.SELF_MIN_GAP_M` | **vlastní úsudek** | Návrat se počítá až po 150 m, aby se nepočítala obyčejná zatáčka. |
| `config.MARKED_TRAIL_COST_FACTOR` | [Klub českých turistů (KČT)](https://www.kct.cz/), [OSM Wiki: Tag:route=hiking](https://wiki.openstreetmap.org/wiki/Tag:route%3Dhiking) | Cesty značené trasy jsou v profilu příroda o 20 % a ve smíšeném o 10 % levnější: běžec se drží značek. Výše slev je náš úsudek. |
| `config.QUIET_HIGHWAY_WEIGHTS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Druhy cest podle wiki; váhy (pěšina levnější, hlavní silnice dražší) jsou náš úsudek. |
| `config._NATURE_HIGHWAY_WEIGHTS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Profil příroda: váhy jsou náš úsudek. |
| `config._MIXED_HIGHWAY_WEIGHTS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Profil smíšený: váhy jsou náš úsudek. |
| `config.TRAIL_HIGHWAYS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Pěšiny, polní a lesní cesty a stezky pro koně. |
| `config.UNPAVED_SURFACES` | [OSM Wiki: Key:surface](https://wiki.openstreetmap.org/wiki/Key:surface) | Nezpevněné povrchy podle wiki. |
| `config.PAVED_SURFACES` | [OSM Wiki: Key:surface](https://wiki.openstreetmap.org/wiki/Key:surface) | Zpevněné povrchy podle wiki. |
| `config.SOFT_SURFACES` | [OSM Wiki: Key:surface](https://wiki.openstreetmap.org/wiki/Key:surface) | Povrchy, které za mokra měknou (tráva, hlína, bláto, písek); výběr je náš. |
| `config.GREEN_TAGS` | [OSM Wiki: Tag:leisure=park](https://wiki.openstreetmap.org/wiki/Tag:leisure%3Dpark), [OSM Wiki: Tag:landuse=forest](https://wiki.openstreetmap.org/wiki/Tag:landuse%3Dforest), [OSM Wiki: Tag:natural=wood](https://wiki.openstreetmap.org/wiki/Tag:natural%3Dwood) | Co se počítá za zeleň; výběr dalších druhů (zahrada, louka, křoviny) je náš. |
| `config.PATH_WIDTH_ESTIMATES` | [OSM Wiki: Key:width](https://wiki.openstreetmap.org/wiki/Key:width), [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Odhad šířky, když ji mapa nemá; čísla jsou náš úsudek. |
| `config.TRACK_WIDTH_BY_TRACKTYPE` | [OSM Wiki: Key:tracktype](https://wiki.openstreetmap.org/wiki/Key:tracktype), [OSM Wiki: Key:width](https://wiki.openstreetmap.org/wiki/Key:width) | Odhad šířky polní cesty podle kvality; čísla jsou náš. |

## Autority

Každá stránka byla přečtena v uvedený den; co z ní neplyne, je v textu označené jako náš výklad.

| Autorita | Druh | Co říká | Licence | Ověřeno |
|---|---|---|---|---|
| [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | map | Hodnoty přístupu (yes, no, private, permit, customers, delivery, destination, permissive, designated); obecné access mohou přebít značky pro konkrétní druh dopravy (foot). | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:foot](https://wiki.openstreetmap.org/wiki/Key:foot) | map | Právní omezení přístupu pro chodce na cestách. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee) | map | fee=yes: za vstup nebo užití se obvykle platí. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | map | Druhy cest a silnic (motorway, trunk, footway, path, track, steps, raceway, construction). | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Cs:Key:highway](https://wiki.openstreetmap.org/wiki/Cs:Key:highway) | map | České použití: motorway = dálnice; trunk = silnice pro motorová vozidla (IP15a) nebo významná silnice. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:layer](https://wiki.openstreetmap.org/wiki/Key:layer) | map | Vzájemná výška křížících se objektů; cesty, které se kříží v jiné výšce, nemají sdílet uzel (zrušil by jejich pořadí). Že sdílený uzel uprostřed mostu je chyba mapy, je náš výklad. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:bridge](https://wiki.openstreetmap.org/wiki/Key:bridge) | map | Most; bridge=boardwalk je lávka z prken nízko nad terénem. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:tunnel](https://wiki.openstreetmap.org/wiki/Key:tunnel) | map | Tunel a podchod; culvert je propustek pod cestou, building_passage průchod domem (výjimka z pravidla layer=-1). | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:highway=steps](https://wiki.openstreetmap.org/wiki/Tag:highway%3Dsteps) | map | Schody na chodnících a pěšinách se směrem stoupání (incline=up/down). Že spojují úrovně i u mostu, je náš výklad. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:barrier](https://wiki.openstreetmap.org/wiki/Key:barrier) | map | Druhy zábran: brána, turniket, závora (lift_gate), sloupek (bollard) ... | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:locked](https://wiki.openstreetmap.org/wiki/Key:locked) | map | locked=yes: brána nebo zábrana je obvykle zamčená a bez klíče se neotevře. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:tourism=zoo](https://wiki.openstreetmap.org/wiki/Tag:tourism%3Dzoo) | map | Zoologická zahrada; wiki doporučuje uvést fee=*. Že je vstup placený, říká požadavek majitele, ne wiki. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:tourism=theme_park](https://wiki.openstreetmap.org/wiki/Tag:tourism%3Dtheme_park) | map | Zábavní park s atrakcemi. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:landuse=military](https://wiki.openstreetmap.org/wiki/Tag:landuse%3Dmilitary) | map | Území k vojenským účelům. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:landuse=cemetery](https://wiki.openstreetmap.org/wiki/Tag:landuse%3Dcemetery) | map | Hřbitov. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:surface](https://wiki.openstreetmap.org/wiki/Key:surface) | map | Povrch cesty. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:tracktype](https://wiki.openstreetmap.org/wiki/Key:tracktype) | map | Kvalita polní a lesní cesty (grade1 pevná až grade5 měkká); wiki uvádí, že ověřitelnost klíče je sporná. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:width](https://wiki.openstreetmap.org/wiki/Key:width) | map | Šířka; bez jednotky v metrech. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:leisure=park](https://wiki.openstreetmap.org/wiki/Tag:leisure%3Dpark) | map | Park k odpočinku a rekreaci. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:landuse=forest](https://wiki.openstreetmap.org/wiki/Tag:landuse%3Dforest) | map | Les, i hospodářský. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:natural=wood](https://wiki.openstreetmap.org/wiki/Tag:natural%3Dwood) | map | Plocha porostlá stromy. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:route=hiking](https://wiki.openstreetmap.org/wiki/Tag:route%3Dhiking) | map | Turistická trasa je relace route=hiking (nebo foot), jejímiž členy jsou všechny cesty trasy. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Tag:natural=water](https://wiki.openstreetmap.org/wiki/Tag:natural%3Dwater) | map | Jakákoli vnitrozemská vodní plocha, od jezera a rybníka po kanál; druh upřesní water=*. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [OSM Wiki: Key:water](https://wiki.openstreetmap.org/wiki/Key:water) | map | Druh vodní plochy: water=pond (rybník, nádrž menší než jezero), lake, reservoir, river, canal ... | CC BY-SA 2.0 (OSM Wiki) | 2026-12-19 |
| [Klub českých turistů (KČT)](https://www.kct.cz/) | institution | KČT značí turistické trasy všech typů (úvodní stránka: „značíme turistické trasy všech typů“). | licence neuvedena; citován jen fakt | 2026-12-19 |
| [Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35 odst. 1 a § 38](https://www.zakonyprolidi.cz/cs/2000-361#p35) | law | Na dálnici jen motorová vozidla s konstrukční rychlostí aspoň 80 km/h; ostatním je vstup, chůze a jízda po dálnici zakázána (§ 35 odst. 1). Totéž platí na silnici pro motorová vozidla (§ 38). Znění 1. 1. 2026 (verze 63). | úřední dílo, autorskoprávně nechráněné (§ 3 písm. a) zák. 121/2000 Sb.) | 2026-12-19 |
| [Nařízení (EU) 2016/399 (Schengenský hraniční kodex), čl. 5](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0399) | law | Vnější hranice lze překročit jen na hraničních přechodech a v jejich stanovené provozní době (odst. 1); výjimky jen s povolením a v nouzi (odst. 2), jinde hrozí sankce (odst. 3). Shodně konsolidované znění k 10. 7. 2024. | © Evropská unie; podmínky dalšího užití neověřeny, citován jen fakt | 2026-12-31 |
| [Nařízení (EU) 2016/399 (Schengenský hraniční kodex), čl. 22](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0399) | law | Vnitřní hranice lze překročit na kterémkoli místě bez hraniční kontroly osob, bez ohledu na státní příslušnost. | © Evropská unie; podmínky dalšího užití neověřeny, citován jen fakt | 2026-12-31 |
| [Evropská unie: země EU (údaj „Schengen area member since“)](https://european-union.europa.eu/principles-countries-history/eu-countries_en) | institution | U 25 zemí EU uvádí členství v schengenském prostoru; u Irska a Kypru ne. | © Evropská unie; podmínky dalšího užití neověřeny, citován jen fakt | 2026-12-31 |
| [Evropská komise: Schengen area](https://home-affairs.ec.europa.eu/policies/schengen/schengen-area_en) | institution | 29 zemí: 25 států EU a Island, Norsko, Švýcarsko a Lichtenštejnsko; na hranicích Kypru kontroly zatím trvají, Irsko se neúčastní (stránka z 27. 5. 2025). | © Evropská unie; podmínky dalšího užití neověřeny, citován jen fakt | 2026-12-31 |
| [OSM Wiki: Tag:barrier=border_control](https://wiki.openstreetmap.org/wiki/Tag:barrier%3Dborder_control) | map | Kontrolní stanoviště na mezinárodní hranici (uzel, cesta nebo plocha), v místě kontroly, ne na čáře hranice; foot=* patří k užitečným doplňkům. amenity=border_control wiki nedoporučuje (nejasný význam), proto se nečte. | CC BY-SA 2.0 (OSM Wiki) | 2026-12-31 |
| [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | owner | Žádné malé smyčky po pěšinách (není poznat odchozí a příchozí cesta); okruh kolem rozeznatelného místa (rybník) je v pořádku; nikdy do placeného nebo zavřeného areálu; žádný skok mezi úrovněmi u mostu a dálnice. | - | 2026-12-16 |
| [Rozhodnutí majitele (18. 12. 2026)](docs/NAPOTOM.md) | owner | Přebíhat se dá všechno kromě dálnice, auta si běžec hlídá sám. | - | 2026-12-18 |
