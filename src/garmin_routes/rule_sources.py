"""Where every routing rule comes from: a named authority with a link, or our own judgement.

Each rule constant (rules.py, route_check.py, the cost and width tables in config.py) has an
entry in RULE_SOURCES. An entry without authorities is our own judgement and says why.
tests/test_rule_sources.py fails when a rule has no entry or names an unknown authority.

Every authority was read on the web (`verified`): the page exists and says what `why` claims.
Where the page says less, `why` marks the rest as our reading. `licence` is that of the page.

`uv run python -m garmin_routes.rule_sources` prints the table (Markdown) for docs/RULE_SOURCES.md.
"""

from __future__ import annotations

from app_kit.authorities import Authority, RuleSource, own, with_ids
from app_kit.authorities import as_markdown as _as_markdown

# How our kinds of authority rank among the shared roles (app_kit.authorities).
ROLES = {"map": "community", "law": "standards"}

_WIKI = "https://wiki.openstreetmap.org/wiki/"
_WIKI_LICENCE = "CC BY-SA 2.0 (OSM Wiki)"
_CHECKED = "2026-12-19"
_CHECKED_BORDERS = "2026-12-31"
_CHECKED_KINDS = "2027-01-02"
_EU_LICENCE = "© Evropská unie; podmínky dalšího užití neověřeny, citován jen fakt"

AUTHORITIES: dict[str, Authority] = with_ids({
    "osm_access": Authority(
        "OSM Wiki: Key:access",
        _WIKI + "Key:access",
        "map",
        "Hodnoty přístupu (yes, no, private, permit, customers, delivery, destination, "
        "permissive, designated); obecné access mohou přebít značky pro konkrétní druh "
        "dopravy (foot).",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_foot": Authority(
        "OSM Wiki: Key:foot",
        _WIKI + "Key:foot",
        "map",
        "Právní omezení přístupu pro chodce na cestách.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_fee": Authority(
        "OSM Wiki: Key:fee",
        _WIKI + "Key:fee",
        "map",
        "fee=yes: za vstup nebo užití se obvykle platí.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_highway": Authority(
        "OSM Wiki: Key:highway",
        _WIKI + "Key:highway",
        "map",
        "Druhy cest a silnic (motorway, trunk, footway, path, track, steps, raceway, "
        "construction).",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_motorroad": Authority(
        "OSM Wiki: Key:motorroad",
        _WIKI + "Key:motorroad",
        "map",
        "Silnice, která není dálnice, ale platí na ní obdobná pravidla a omezení přístupu; "
        "obvykle znamená foot=no, přesný význam závisí na zemi.",
        _WIKI_LICENCE,
        _CHECKED_KINDS,
    ),
    "osm_sac_scale": Authority(
        "OSM Wiki: Key:sac_scale",
        _WIKI + "Key:sac_scale",
        "map",
        "Obtížnost horských cest. demanding_alpine_hiking (T5): lezecké úseky UIAA I-II, "
        "exponovaný terén, lano, mačky a cepín; difficult_alpine_hiking (T6): delší lezení "
        "UIAA II, velmi exponované.",
        _WIKI_LICENCE,
        _CHECKED_KINDS,
    ),
    "osm_cz_highway": Authority(
        "OSM Wiki: Cs:Key:highway",
        _WIKI + "Cs:Key:highway",
        "map",
        "České použití: motorway = dálnice; trunk = silnice pro motorová vozidla (IP15a) nebo"
        " významná silnice.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_layer": Authority(
        "OSM Wiki: Key:layer",
        _WIKI + "Key:layer",
        "map",
        "Vzájemná výška křížících se objektů; cesty, které se kříží v jiné výšce, nemají "
        "sdílet uzel (zrušil by jejich pořadí). Že sdílený uzel uprostřed mostu je chyba "
        "mapy, je náš výklad.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_bridge": Authority(
        "OSM Wiki: Key:bridge",
        _WIKI + "Key:bridge",
        "map",
        "Most; bridge=boardwalk je lávka z prken nízko nad terénem.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_tunnel": Authority(
        "OSM Wiki: Key:tunnel",
        _WIKI + "Key:tunnel",
        "map",
        "Tunel a podchod; culvert je propustek pod cestou, building_passage průchod domem "
        "(výjimka z pravidla layer=-1).",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_steps": Authority(
        "OSM Wiki: Tag:highway=steps",
        _WIKI + "Tag:highway%3Dsteps",
        "map",
        "Schody na chodnících a pěšinách se směrem stoupání (incline=up/down). Že spojují "
        "úrovně i u mostu, je náš výklad.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_barrier": Authority(
        "OSM Wiki: Key:barrier",
        _WIKI + "Key:barrier",
        "map",
        "Druhy zábran: brána, turniket, závora (lift_gate), sloupek (bollard) ...",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_locked": Authority(
        "OSM Wiki: Key:locked",
        _WIKI + "Key:locked",
        "map",
        "locked=yes: brána nebo zábrana je obvykle zamčená a bez klíče se neotevře.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_zoo": Authority(
        "OSM Wiki: Tag:tourism=zoo",
        _WIKI + "Tag:tourism%3Dzoo",
        "map",
        "Zoologická zahrada; wiki doporučuje uvést fee=*. Že je vstup placený, říká požadavek"
        " majitele, ne wiki.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_theme_park": Authority(
        "OSM Wiki: Tag:tourism=theme_park",
        _WIKI + "Tag:tourism%3Dtheme_park",
        "map",
        "Zábavní park s atrakcemi.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_military": Authority(
        "OSM Wiki: Tag:landuse=military",
        _WIKI + "Tag:landuse%3Dmilitary",
        "map",
        "Území k vojenským účelům.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_cemetery": Authority(
        "OSM Wiki: Tag:landuse=cemetery",
        _WIKI + "Tag:landuse%3Dcemetery",
        "map",
        "Hřbitov.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_surface": Authority(
        "OSM Wiki: Key:surface",
        _WIKI + "Key:surface",
        "map",
        "Povrch cesty.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_tracktype": Authority(
        "OSM Wiki: Key:tracktype",
        _WIKI + "Key:tracktype",
        "map",
        "Kvalita polní a lesní cesty (grade1 pevná až grade5 měkká); wiki uvádí, že "
        "ověřitelnost klíče je sporná.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_width": Authority(
        "OSM Wiki: Key:width",
        _WIKI + "Key:width",
        "map",
        "Šířka; bez jednotky v metrech.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_park": Authority(
        "OSM Wiki: Tag:leisure=park",
        _WIKI + "Tag:leisure%3Dpark",
        "map",
        "Park k odpočinku a rekreaci.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_forest": Authority(
        "OSM Wiki: Tag:landuse=forest",
        _WIKI + "Tag:landuse%3Dforest",
        "map",
        "Les, i hospodářský.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_wood": Authority(
        "OSM Wiki: Tag:natural=wood",
        _WIKI + "Tag:natural%3Dwood",
        "map",
        "Plocha porostlá stromy.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_route_hiking": Authority(
        "OSM Wiki: Tag:route=hiking",
        _WIKI + "Tag:route%3Dhiking",
        "map",
        "Turistická trasa je relace route=hiking (nebo foot), jejímiž členy jsou všechny cesty "
        "trasy.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_natural_water": Authority(
        "OSM Wiki: Tag:natural=water",
        _WIKI + "Tag:natural%3Dwater",
        "map",
        "Jakákoli vnitrozemská vodní plocha, od jezera a rybníka po kanál; druh upřesní water=*.",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "osm_water": Authority(
        "OSM Wiki: Key:water",
        _WIKI + "Key:water",
        "map",
        "Druh vodní plochy: water=pond (rybník, nádrž menší než jezero), lake, reservoir, "
        "river, canal ...",
        _WIKI_LICENCE,
        _CHECKED,
    ),
    "kct": Authority(
        "Klub českých turistů (KČT)",
        "https://www.kct.cz/",
        "institution",
        "KČT značí turistické trasy všech typů (úvodní stránka: „značíme turistické trasy "
        "všech typů“).",
        "licence neuvedena; citován jen fakt",
        _CHECKED,
    ),
    "cz_361_2000_s35": Authority(
        "Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35 odst. 1 a § 38",
        "https://www.zakonyprolidi.cz/cs/2000-361#p35",
        "law",
        "Na dálnici jen motorová vozidla s konstrukční rychlostí aspoň 80 km/h; ostatním je "
        "vstup, chůze a jízda po dálnici zakázána (§ 35 odst. 1). Totéž platí na silnici pro "
        "motorová vozidla (§ 38). Znění 1. 1. 2026 (verze 63).",
        "úřední dílo, autorskoprávně nechráněné (§ 3 písm. a) zák. 121/2000 Sb.)",
        _CHECKED,
    ),
    "schengen_borders_code_5": Authority(
        "Nařízení (EU) 2016/399 (Schengenský hraniční kodex), čl. 5",
        "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0399",
        "law",
        "Vnější hranice lze překročit jen na hraničních přechodech a v jejich stanovené provozní "
        "době (odst. 1); výjimky jen s povolením a v nouzi (odst. 2), jinde hrozí sankce "
        "(odst. 3). Shodně konsolidované znění k 10. 7. 2024.",
        _EU_LICENCE,
        _CHECKED_BORDERS,
    ),
    "schengen_borders_code_22": Authority(
        "Nařízení (EU) 2016/399 (Schengenský hraniční kodex), čl. 22",
        "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32016R0399",
        "law",
        "Vnitřní hranice lze překročit na kterémkoli místě bez hraniční kontroly osob, bez "
        "ohledu na státní příslušnost.",
        _EU_LICENCE,
        _CHECKED_BORDERS,
    ),
    "eu_countries": Authority(
        "Evropská unie: země EU (údaj „Schengen area member since“)",
        "https://european-union.europa.eu/principles-countries-history/eu-countries_en",
        "institution",
        "U 25 zemí EU uvádí členství v schengenském prostoru; u Irska a Kypru ne.",
        _EU_LICENCE,
        _CHECKED_BORDERS,
    ),
    "eu_schengen_area": Authority(
        "Evropská komise: Schengen area",
        "https://home-affairs.ec.europa.eu/policies/schengen/schengen-area_en",
        "institution",
        "29 zemí: 25 států EU a Island, Norsko, Švýcarsko a Lichtenštejnsko; na hranicích Kypru "
        "kontroly zatím trvají, Irsko se neúčastní (stránka z 27. 5. 2025).",
        _EU_LICENCE,
        _CHECKED_BORDERS,
    ),
    "osm_border_control": Authority(
        "OSM Wiki: Tag:barrier=border_control",
        _WIKI + "Tag:barrier%3Dborder_control",
        "map",
        "Kontrolní stanoviště na mezinárodní hranici (uzel, cesta nebo plocha), v místě "
        "kontroly, ne na čáře hranice; foot=* patří k užitečným doplňkům. "
        "amenity=border_control wiki nedoporučuje (nejasný význam), proto se nečte.",
        _WIKI_LICENCE,
        _CHECKED_BORDERS,
    ),
    "owner_2026_12_16": Authority(
        "Požadavek majitele (16. 12. 2026)",
        "docs/NAPOTOM.md",
        "owner",
        "Žádné malé smyčky po pěšinách (není poznat odchozí a příchozí cesta); okruh kolem "
        "rozeznatelného místa (rybník) je v pořádku; nikdy do placeného nebo zavřeného "
        "areálu; žádný skok mezi úrovněmi u mostu a dálnice.",
        "-",
        "2026-12-16",
    ),
    "owner_2026_12_18": Authority(
        "Rozhodnutí majitele (18. 12. 2026)",
        "docs/NAPOTOM.md",
        "owner",
        "Přebíhat se dá všechno kromě dálnice, auta si běžec hlídá sám.",
        "-",
        "2026-12-18",
    ),
})

RULE_SOURCES: dict[str, RuleSource] = {
    # ------------------------------------------------------------ rules.py: access
    "rules.FOOT_ALLOWED": RuleSource(
        ("osm_foot", "osm_access"),
        "Hodnoty foot, které chodce výslovně pouštějí; foot má přednost před access, ne však "
        "před fee=yes: kdo zaplatí, smí, běžec v okruhu platit nemá (náš úsudek).",
    ),
    "rules.FOOT_CLOSED": RuleSource(("osm_foot",), "foot=no a foot=private chodce nepouští."),
    "rules.ACCESS_CLOSED": RuleSource(
        ("osm_access",),
        "access=no, private, permit (jen s povolením) a military nikoho nepouští. "
        "access=emergency wiki uvádí jen jako častou chybu místo emergency=yes; že znamená "
        "„jen pro záchranáře“, je náš výklad.",
    ),
    "rules.ACCESS_RESTRICTED": RuleSource(
        ("osm_access",),
        "customers a delivery: jen zákazníci a zásobování. Že je to jen dražší a ne zakázané, "
        "je náš úsudek: chodce tam obvykle nikdo nevyhodí.",
    ),
    "rules.NON_WALKABLE_HIGHWAYS": RuleSource(
        ("cz_361_2000_s35", "osm_cz_highway", "osm_highway", "osm_motorroad"),
        "Po dálnici a silnici pro motorová vozidla (motorway, trunk a jejich nájezdy) chodit "
        "zakazuje zákon; raceway je závodní dráha; busway a bus_guideway jen pro autobusy; "
        "proposed, construction, abandoned a razed jsou cesty mimo provoz (náš výklad). "
        "Stejně se zachází se silnicí s motorroad=yes "
        "(silnice pro motorová vozidla bez highway=trunk): podél ne, přes ni ano.",
    ),
    "rules.UNRUNNABLE_HIGHWAYS": RuleSource(
        ("osm_highway",),
        "Zajištěná lezecká cesta, chodba v budově, výtah, únikový pruh pro kamiony, nouzové "
        "stání, odpočívka a areál čerpací stanice. Že se tam neběhá ani s foot=yes, je náš "
        "úsudek.",
    ),
    "rules.UNRUNNABLE_SAC_SCALE": RuleSource(
        ("osm_sac_scale",),
        "Dva nejtěžší stupně (T5 a T6) chtějí lezení a lano; že tam okruh nevede, je náš úsudek.",
    ),
    "rules.MOTOR_ROADS": RuleSource(
        ("cz_361_2000_s35", "osm_cz_highway"),
        "Silnice, které chodec nesmí přejít v úrovni ani po nich jít.",
    ),
    "rules.MOTOR_LINKS": RuleSource(
        ("osm_highway",), "Nájezdy a sjezdy (motorway_link, trunk_link)."
    ),
    "rules.CROSSABLE_MOTOR_KINDS": RuleSource(
        ("owner_2026_12_18",),
        "Trunk a jeho nájezdy smí trasa přeběhnout kdekoli (rozhodl majitel), podél nich nevede. "
        "Zákon (§ 35 zák. 361/2000 Sb.) chodce na silnici pro motorová vozidla nepouští; "
        "riziko nese běžec. Dálnici nikdy.",
    ),
    "rules.SLIP_ROAD_CROSSING_NEAR_M": RuleSource(
        ("cz_361_2000_s35",),
        "Nájezd na dálnici je součást dálnice a vstup na ni zákon zakazuje. Kde mapa u nájezdu "
        "ukazuje přechod nebo semafor (do 40 m), bereme ho jako přechod: obojí je náš úsudek.",
    ),
    "rules.RESTRICTED_COST_FACTOR": own(
        "Čtyřnásobná cena: okruh tudy vede, jen když jinudy nejde."
    ),
    # ------------------------------------------------------------ rules.py: areas
    "rules.CLOSED_TOURISM": RuleSource(
        ("osm_zoo", "osm_theme_park", "osm_fee", "owner_2026_12_16"),
        "ZOO, zábavní park a akvárium jsou uzavřené, pokud nemají fee=no nebo veřejný přístup. "
        "Placený vstup do ZOO je požadavek majitele; akvárium jsme přidali sami.",
    ),
    "rules.CLOSED_LEISURE": RuleSource(("osm_fee", "owner_2026_12_16"), "Aquapark: placený vstup."),
    "rules.CLOSED_LANDUSE": RuleSource(("osm_military",), "Vojenský prostor je nepřístupný."),
    "rules.PLACE_TOURISM": RuleSource(
        ("osm_access", "osm_fee"),
        "Atrakce a muzea: uzavřené jen s fee=yes nebo soukromým přístupem. Výběr druhů je náš.",
    ),
    "rules.PLACE_LEISURE": RuleSource(
        ("osm_access", "osm_fee"),
        "Zahrady, sportoviště, koupaliště ...: uzavřené jen s fee=yes nebo soukromým přístupem. "
        "Výběr druhů je náš.",
    ),
    "rules.PLACE_LANDUSE": RuleSource(
        ("osm_access",),
        "Průmysl, stavby, železnice, lomy, zahrádky: uzavřené s access=private|no. Lesy, louky "
        "a chráněná území ne, tam access míří na vozidla (náš úsudek).",
    ),
    "rules.NEVER_AREA_AMENITY": own(
        "Parkoviště nikdy: jejich fee a access platí pro auta, ne pro chodce."
    ),
    "rules.PUBLIC_STREETS": own(
        "Obrys areálu bývá kreslen středem ulice kolem něj; veřejnou ulici (residential a "
        "výše) proto areál nikdy neuzavře."
    ),
    "rules.AREA_INSIDE_SHARE": own(
        "Cesta je v areálu, když v něm leží víc než polovina její délky."
    ),
    "rules.AREA_INSIDE_MAX_M": own(
        "Dlouhou cestu uzavře i souvislý úsek přes 100 m uvnitř: říznout roh areálu nevadí, "
        "běžet jím ano."
    ),
    "rules.AREA_INSET_M": own("Obrys se zmenší o 5 m, aby cesta podél plotu nebyla uvnitř."),
    "rules.BLOCKING_BARRIERS": RuleSource(
        ("osm_barrier", "osm_locked", "osm_access"),
        "Brány, turnikety, vchody, zdi a ploty zastaví chodce, když jsou zamčené, placené "
        "nebo access/foot říká ne. Závory (lift_gate) a sloupky (bollard) zastaví jen auta.",
    ),
    # ------------------------------------------------------------ rules.py: levels
    "rules.LEVEL_CONNECTORS": RuleSource(
        ("osm_steps", "osm_layer"), "Schody spojují úrovně kdekoli."
    ),
    "rules.GROUND_BRIDGES": RuleSource(
        ("osm_bridge",), "bridge=boardwalk je lávka v úrovni terénu, ne most nad něčím."
    ),
    "rules.GROUND_TUNNELS": RuleSource(
        ("osm_tunnel",),
        "building_passage (průchod domem), culvert, covered a flooded jsou v úrovni terénu.",
    ),
    "rules.MAX_LEVEL": RuleSource(
        ("osm_layer",), "layer má smysl od -5 do 5; větší hodnoty jsou chyby mapy a ořežou se."
    ),
    "rules.THROUGH_MAX_COS": own(
        "Dva kusy mostu se v uzlu navazují (uzel je uprostřed mostu), když z něj vedou "
        "aspoň o 120° od sebe; ostřejší úhel znamená dva mosty z jednoho předmostí."
    ),
    "rules.BENT_THROUGH_MAX_COS": own(
        "Most se v uzlu smí i lomit, nejvýš do pravého úhlu: kusy jsou pak jeden most, když "
        "jsou téže silnice (druh a název) a pod uzlem mezi nimi prochází jiná cesta."
    ),
    "rules.WATER_LOOP_SHARE": RuleSource(
        ("owner_2026_12_16",),
        "Malé kolečko kolem rybníka nevadí, běžec ho pozná. Že voda musí krýt aspoň 30 % "
        "plochy uvnitř kolečka, je náš úsudek.",
    ),
    "rules.WATER_NATURAL": RuleSource(
        ("osm_natural_water",), "Stojatá voda, kterou běžec pozná ze břehu."
    ),
    "rules.WATER_LANDUSE": RuleSource(
        ("osm_water",), "Nádrže (reservoir, basin) jsou také stojatá voda; výběr je náš."
    ),
    "rules.FLOWING_WATER": RuleSource(
        ("osm_water",),
        "Řeky, potoky a kanály nejsou rybník: kolečko přes dva mosty se kolem vody nepočítá "
        "(náš úsudek).",
    ),
    "rules.TRAIL_ROUTES": RuleSource(
        ("osm_route_hiking", "kct"),
        "Značené pěší trasy jsou relace route=hiking a route=foot; v Česku je značí KČT.",
    ),
    # ------------------------------------------------------------ rules.py: state borders
    "rules.SCHENGEN_STATES": RuleSource(
        ("schengen_borders_code_22", "eu_countries", "eu_schengen_area"),
        "Mezi dvěma z těchto států se hranice smí přejít kdekoli. Jiná nebo neznámá země "
        "znamená vnější hranici (náš opatrný výklad, i pro Monako, San Marino a Vatikán).",
    ),
    "rules.INNER_STATES": RuleSource(
        ("eu_countries", "eu_schengen_area"),
        "Státy, které na souši sousedí jen se zeměmi Schengenu (náš výběr ze seznamu). Jen tady "
        "smí plánování pokračovat, když se poloha hranic nedá zjistit.",
    ),
    "rules.INNER_STATE_BOXES": own(
        "Hrubé obdélníky těchto států (jen evropská pevnina). Kód země poslaný se startem platí, "
        "jen když start leží v obdélníku; každý je přes 100 km od nejbližší vnější hranice."
    ),
    "rules.BORDER_CONTROL_BARRIERS": RuleSource(
        ("schengen_borders_code_5", "osm_border_control"),
        "Vnější hranice jen na hraničním přechodu, u kterého mapa výslovně povoluje "
        "chodce (foot). Přechod bez údaje je zavřený. Provozní dobu ani doklady aplikace nehlídá.",
    ),
    "rules.BORDER_CONTROL_NEAR_M": own(
        "Hranici smí cesta protnout jen do 50 m od stanoviště přechodu v mapě."
    ),
    # ------------------------------------------------------------ route_check.py: small loops
    "route_check.SMALL_LOOP_MIN_M": RuleSource(
        ("owner_2026_12_16",),
        "Malá smyčka je kolečko kratší než 1 km. Hranice 1 km je náš úsudek k požadavku majitele.",
    ),
    "route_check.SMALL_LOOP_SHARE": RuleSource(
        ("owner_2026_12_16",),
        "Tenká smyčka (tam a zpět podél téže ulice) do čtvrtiny okruhu je chyba. Čtvrtina je "
        "náš úsudek.",
    ),
    "route_check.THIN_ROUNDNESS": own(
        "Tenká smyčka: kruhovitost 4πA/L² pod 0,2 (kruh má 1, čtverec 0,79)."
    ),
    "route_check.SELF_NEAR_M": own(
        "Stopa se vrací k sobě, když je do 25 m od místa, kudy už vedla (šířka ulice)."
    ),
    "route_check.SELF_MIN_GAP_M": own(
        "Návrat se počítá až po 150 m, aby se nepočítala obyčejná zatáčka."
    ),
    "route_check.SHORT_LAP_MIN_M": own(
        "Kratší kolečko (od 50 m) se počítá, jen když se stopa vrátí přesně do stejného bodu: "
        "blízko sebe jsou i ramena každé křižovatky."
    ),
    # ------------------------------------------------------------ config.py: suitability
    "config.MARKED_TRAIL_COST_FACTOR": RuleSource(
        ("kct", "osm_route_hiking"),
        "Cesty značené trasy jsou v profilu příroda o 20 % a ve smíšeném o 10 % levnější: "
        "běžec se drží značek. Výše slev je náš úsudek.",
    ),
    "config.QUIET_HIGHWAY_WEIGHTS": RuleSource(
        ("osm_highway",),
        "Druhy cest podle wiki; váhy (pěšina levnější, hlavní silnice dražší) jsou náš úsudek.",
    ),
    "config._NATURE_HIGHWAY_WEIGHTS": RuleSource(
        ("osm_highway",), "Profil příroda: váhy jsou náš úsudek."
    ),
    "config._MIXED_HIGHWAY_WEIGHTS": RuleSource(
        ("osm_highway",), "Profil smíšený: váhy jsou náš úsudek."
    ),
    "config.TRAIL_HIGHWAYS": RuleSource(
        ("osm_highway",), "Pěšiny, polní a lesní cesty a stezky pro koně."
    ),
    "config.UNPAVED_SURFACES": RuleSource(("osm_surface",), "Nezpevněné povrchy podle wiki."),
    "config.PAVED_SURFACES": RuleSource(("osm_surface",), "Zpevněné povrchy podle wiki."),
    "config.SOFT_SURFACES": RuleSource(
        ("osm_surface",),
        "Povrchy, které za mokra měknou (tráva, hlína, bláto, písek); výběr je náš.",
    ),
    "config.GREEN_TAGS": RuleSource(
        ("osm_park", "osm_forest", "osm_wood"),
        "Co se počítá za zeleň; výběr dalších druhů (zahrada, louka, křoviny) je náš.",
    ),
    "config.PATH_WIDTH_ESTIMATES": RuleSource(
        ("osm_width", "osm_highway"),
        "Odhad šířky, když ji mapa nemá; čísla jsou náš úsudek.",
    ),
    "config.TRACK_WIDTH_BY_TRACKTYPE": RuleSource(
        ("osm_tracktype", "osm_width"), "Odhad šířky polní cesty podle kvality; čísla jsou náš."
    ),
}


def as_markdown() -> str:
    return _as_markdown(
        RULE_SOURCES,
        AUTHORITIES,
        "Zdroje pravidel tras",
        "`src/garmin_routes/rule_sources.py` (`uv run python -m garmin_routes.rule_sources`)",
    )


if __name__ == "__main__":
    print(as_markdown())
