# Zdroje pravidel tras

Vygenerováno z `src/garmin_routes/rule_sources.py` (`uv run python -m garmin_routes.rule_sources`). Pravidlo bez zdroje je **vlastní úsudek**.

## Pravidla

| Pravidlo | Zdroj | Poznámka |
|---|---|---|
| `rules.FOOT_ALLOWED` | [OSM Wiki: Key:foot](https://wiki.openstreetmap.org/wiki/Key:foot), [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | Hodnoty foot, které chodce výslovně pouštějí; foot má přednost před access. |
| `rules.FOOT_CLOSED` | [OSM Wiki: Key:foot](https://wiki.openstreetmap.org/wiki/Key:foot) | foot=no a foot=private chodce nepouští. |
| `rules.ACCESS_CLOSED` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | access=no, private, permit (jen s povolením) a military nikoho nepouští. |
| `rules.ACCESS_RESTRICTED` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | customers a delivery: jen zákazníci a zásobování. Že je to jen dražší a ne zakázané, je náš úsudek: chodce tam obvykle nikdo nevyhodí. |
| `rules.NON_WALKABLE_HIGHWAYS` | [Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35](https://www.zakonyprolidi.cz/cs/2000-361#p35), [OSM Wiki: Cs:Key:highway](https://wiki.openstreetmap.org/wiki/Cs:Key:highway), [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Dálnice a silnice pro motorová vozidla (motorway, trunk a jejich nájezdy) chodcům zakazuje zákon; raceway, proposed, construction, abandoned, razed nejsou podle wiki cesty v provozu. |
| `rules.MOTOR_ROADS` | [Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35](https://www.zakonyprolidi.cz/cs/2000-361#p35), [OSM Wiki: Cs:Key:highway](https://wiki.openstreetmap.org/wiki/Cs:Key:highway) | Silnice, které chodec nesmí přejít v úrovni ani po nich jít. |
| `rules.MOTOR_LINKS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Nájezdy a sjezdy (motorway_link, trunk_link). |
| `rules.TRUNK_CROSSING_NEAR_M` | [Rozhodnutí majitele (18. 12. 2026)](docs/NAPOTOM.md), [Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35](https://www.zakonyprolidi.cz/cs/2000-361#p35) | Přes trunk pustíme na vyznačeném přechodu nebo semaforu do 40 m (rozhodl majitel). Zákon chodce na silnici pro motorová vozidla nepouští; zmapovaný přechod ale znamená, že tahle trunk silnicí pro motorová vozidla není (trunk se v ČR značí i jiné silnice). Vzdálenost 40 m je náš úsudek. Dálnici nikdy. |
| `rules.RESTRICTED_COST_FACTOR` | **vlastní úsudek** | Čtyřnásobná cena: okruh tudy vede, jen když jinudy nejde. |
| `rules.CLOSED_TOURISM` | [OSM Wiki: Tag:tourism=zoo](https://wiki.openstreetmap.org/wiki/Tag:tourism%3Dzoo), [OSM Wiki: Tag:tourism=theme_park](https://wiki.openstreetmap.org/wiki/Tag:tourism%3Dtheme_park), [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee), [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | ZOO, zábavní park a akvárium mají kontrolovaný placený vstup; uzavřené, pokud nemají fee=no nebo veřejný přístup. |
| `rules.CLOSED_LEISURE` | [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee), [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | Aquapark: placený vstup. |
| `rules.CLOSED_LANDUSE` | [OSM Wiki: Tag:landuse=military](https://wiki.openstreetmap.org/wiki/Tag:landuse%3Dmilitary) | Vojenský prostor je nepřístupný. |
| `rules.PLACE_TOURISM` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access), [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee) | Atrakce a muzea: uzavřené jen s fee=yes nebo soukromým přístupem. Výběr druhů je náš. |
| `rules.PLACE_LEISURE` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access), [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee) | Zahrady, sportoviště, koupaliště ...: uzavřené jen s fee=yes nebo soukromým přístupem. Výběr druhů je náš. |
| `rules.PLACE_LANDUSE` | [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | Průmysl, stavby, železnice, lomy, zahrádky: uzavřené s access=private|no. Lesy, louky a chráněná území ne, tam access míří na vozidla (náš úsudek). |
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
| `route_check.SMALL_LOOP_MIN_M` | [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | Malá smyčka je kolečko kratší než 1 km. Hranice 1 km je náš úsudek k požadavku majitele. |
| `route_check.SMALL_LOOP_SHARE` | [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | Tenká smyčka (tam a zpět podél téže ulice) do čtvrtiny okruhu je chyba. Čtvrtina je náš úsudek. |
| `route_check.THIN_ROUNDNESS` | **vlastní úsudek** | Tenká smyčka: kruhovitost 4πA/L² pod 0,2 (kruh má 1, čtverec 0,79). |
| `route_check.SELF_NEAR_M` | **vlastní úsudek** | Stopa se vrací k sobě, když je do 25 m od místa, kudy už vedla (šířka ulice). |
| `route_check.SELF_MIN_GAP_M` | **vlastní úsudek** | Návrat se počítá až po 150 m, aby se nepočítala obyčejná zatáčka. |
| `config.QUIET_HIGHWAY_WEIGHTS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Druhy cest podle wiki; váhy (pěšina levnější, hlavní silnice dražší) jsou náš úsudek. |
| `config._NATURE_HIGHWAY_WEIGHTS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Profil příroda: váhy jsou náš úsudek. |
| `config._MIXED_HIGHWAY_WEIGHTS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Profil smíšený: váhy jsou náš úsudek. |
| `config.TRAIL_HIGHWAYS` | [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Pěšiny, polní a lesní cesty a stezky pro koně. |
| `config.UNPAVED_SURFACES` | [OSM Wiki: Key:surface](https://wiki.openstreetmap.org/wiki/Key:surface) | Nezpevněné povrchy podle wiki. |
| `config.PAVED_SURFACES` | [OSM Wiki: Key:surface](https://wiki.openstreetmap.org/wiki/Key:surface) | Zpevněné povrchy podle wiki. |
| `config.SOFT_SURFACES` | [OSM Wiki: Key:surface](https://wiki.openstreetmap.org/wiki/Key:surface) | Povrchy, které za mokra měknou (tráva, hlína, bláto, písek); výběr je náš. |
| `config.GREEN_TAGS` | [OSM Wiki: Map features (leisure, landuse, natural)](https://wiki.openstreetmap.org/wiki/Map_features) | Co se počítá za zeleň. |
| `config.PATH_WIDTH_ESTIMATES` | [OSM Wiki: Key:width](https://wiki.openstreetmap.org/wiki/Key:width), [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | Odhad šířky, když ji mapa nemá; čísla jsou náš úsudek. |
| `config.TRACK_WIDTH_BY_TRACKTYPE` | [OSM Wiki: Key:tracktype](https://wiki.openstreetmap.org/wiki/Key:tracktype), [OSM Wiki: Key:width](https://wiki.openstreetmap.org/wiki/Key:width) | Odhad šířky polní cesty podle kvality; čísla jsou náš. |

## Autority

| Autorita | Druh | Proč |
|---|---|---|
| [OSM Wiki: Key:access](https://wiki.openstreetmap.org/wiki/Key:access) | map | Význam hodnot přístupu (yes, no, private, permit, customers, delivery, destination, permissive, designated) a pravidlo, že konkrétní druh dopravy (foot) má přednost před obecným access. |
| [OSM Wiki: Key:foot](https://wiki.openstreetmap.org/wiki/Key:foot) | map | Přístup pro chodce na cestě. |
| [OSM Wiki: Key:fee](https://wiki.openstreetmap.org/wiki/Key:fee) | map | Vstup nebo užití za poplatek. |
| [OSM Wiki: Key:highway](https://wiki.openstreetmap.org/wiki/Key:highway) | map | Druhy cest a silnic (motorway, trunk, footway, path, track, steps ...). |
| [OSM Wiki: Cs:Key:highway](https://wiki.openstreetmap.org/wiki/Cs:Key:highway) | map | České použití druhů silnic: motorway = dálnice, trunk = silnice pro motorová vozidla. |
| [OSM Wiki: Key:layer](https://wiki.openstreetmap.org/wiki/Key:layer) | map | Vzájemná výška křížících se objektů; cesty v různých vrstvách se nespojují. |
| [OSM Wiki: Key:bridge](https://wiki.openstreetmap.org/wiki/Key:bridge) | map | Most; bridge=boardwalk je lávka (chodník na kůlech) v úrovni terénu. |
| [OSM Wiki: Key:tunnel](https://wiki.openstreetmap.org/wiki/Key:tunnel) | map | Tunel a podchod; building_passage je průchod domem, culvert propustek. |
| [OSM Wiki: Tag:highway=steps](https://wiki.openstreetmap.org/wiki/Tag:highway%3Dsteps) | map | Schody spojují různé výšky, i most se zemí. |
| [OSM Wiki: Key:barrier](https://wiki.openstreetmap.org/wiki/Key:barrier) | map | Druhy zábran: brána, turniket, závora (lift_gate), sloupek (bollard) ... |
| [OSM Wiki: Key:locked](https://wiki.openstreetmap.org/wiki/Key:locked) | map | Zamčená brána nebo vstup. |
| [OSM Wiki: Tag:tourism=zoo](https://wiki.openstreetmap.org/wiki/Tag:tourism%3Dzoo) | map | Zoologická zahrada; vstup do ní se obvykle platí (fee). |
| [OSM Wiki: Tag:tourism=theme_park](https://wiki.openstreetmap.org/wiki/Tag:tourism%3Dtheme_park) | map | Zábavní park se vstupem. |
| [OSM Wiki: Tag:landuse=military](https://wiki.openstreetmap.org/wiki/Tag:landuse%3Dmilitary) | map | Vojenský prostor. |
| [OSM Wiki: Tag:landuse=cemetery](https://wiki.openstreetmap.org/wiki/Tag:landuse%3Dcemetery) | map | Hřbitov. |
| [OSM Wiki: Key:surface](https://wiki.openstreetmap.org/wiki/Key:surface) | map | Povrch cesty. |
| [OSM Wiki: Key:tracktype](https://wiki.openstreetmap.org/wiki/Key:tracktype) | map | Kvalita polní a lesní cesty (grade1 zpevněná až grade5 měkká). |
| [OSM Wiki: Key:width](https://wiki.openstreetmap.org/wiki/Key:width) | map | Šířka cesty v metrech. |
| [OSM Wiki: Map features (leisure, landuse, natural)](https://wiki.openstreetmap.org/wiki/Map_features) | map | Parky, lesy, louky a další zeleň. |
| [Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35](https://www.zakonyprolidi.cz/cs/2000-361#p35) | law | Dálnici a silnici pro motorová vozidla smějí užívat jen motorová vozidla (s nejvyšší dovolenou rychlostí aspoň 80 km/h); chodci na ni nesmějí. |
| [Požadavek majitele (16. 12. 2026)](docs/NAPOTOM.md) | owner | Žádné malé smyčky po pěšinách (není poznat odchozí a příchozí cesta); okruh kolem rozeznatelného místa (rybník) je v pořádku; nikdy do placeného nebo zavřeného areálu; žádný skok mezi úrovněmi u mostu a dálnice. |
| [Rozhodnutí majitele (18. 12. 2026)](docs/NAPOTOM.md) | owner | Přes silnici trasa vést může, auta si běžec hlídá sám; přechod přes trunk na zakresleném přechodu nebo semaforu zůstává povolený. |

## Zatím nevyužité

- Značení KČT (Klub českých turistů, https://kct.cz): značené turistické trasy jsou v OSM jako relace `route=hiking` s `osmc:symbol`. Plánovač je zatím nepoužívá; mohly by zlevnit značené cesty v profilu příroda.
