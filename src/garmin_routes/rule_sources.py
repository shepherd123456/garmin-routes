"""Where every routing rule comes from: a named authority with a link, or our own judgement.

Each rule constant (rules.py, route_check.py, the cost and width tables in config.py) has an
entry in RULE_SOURCES. An entry without authorities is our own judgement and says why.
tests/test_rule_sources.py fails when a rule has no entry or names an unknown authority.

`uv run python -m garmin_routes.rule_sources` prints the table (Markdown) for docs/RULE_SOURCES.md.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Authority:
    name: str
    url: str
    kind: str  # "map" (tag meaning), "law" (traffic rules), "owner" (the runner's own requirement)
    why: str


@dataclass(frozen=True, slots=True)
class RuleSource:
    authorities: tuple[str, ...]  # keys of AUTHORITIES; empty: our own judgement
    note: str  # Czech: what the source says, or why we decided so

    @property
    def own_judgement(self) -> bool:
        return not self.authorities


_WIKI = "https://wiki.openstreetmap.org/wiki/"

AUTHORITIES: dict[str, Authority] = {
    "osm_access": Authority(
        "OSM Wiki: Key:access",
        _WIKI + "Key:access",
        "map",
        "Význam hodnot přístupu (yes, no, private, permit, customers, delivery, destination, "
        "permissive, designated) a pravidlo, že konkrétní druh dopravy (foot) má přednost "
        "před obecným access.",
    ),
    "osm_foot": Authority(
        "OSM Wiki: Key:foot", _WIKI + "Key:foot", "map", "Přístup pro chodce na cestě."
    ),
    "osm_fee": Authority(
        "OSM Wiki: Key:fee", _WIKI + "Key:fee", "map", "Vstup nebo užití za poplatek."
    ),
    "osm_highway": Authority(
        "OSM Wiki: Key:highway",
        _WIKI + "Key:highway",
        "map",
        "Druhy cest a silnic (motorway, trunk, footway, path, track, steps ...).",
    ),
    "osm_cz_highway": Authority(
        "OSM Wiki: Cs:Key:highway",
        _WIKI + "Cs:Key:highway",
        "map",
        "České použití druhů silnic: motorway = dálnice, trunk = silnice pro motorová vozidla.",
    ),
    "osm_layer": Authority(
        "OSM Wiki: Key:layer",
        _WIKI + "Key:layer",
        "map",
        "Vzájemná výška křížících se objektů; cesty v různých vrstvách se nespojují.",
    ),
    "osm_bridge": Authority(
        "OSM Wiki: Key:bridge",
        _WIKI + "Key:bridge",
        "map",
        "Most; bridge=boardwalk je lávka (chodník na kůlech) v úrovni terénu.",
    ),
    "osm_tunnel": Authority(
        "OSM Wiki: Key:tunnel",
        _WIKI + "Key:tunnel",
        "map",
        "Tunel a podchod; building_passage je průchod domem, culvert propustek.",
    ),
    "osm_steps": Authority(
        "OSM Wiki: Tag:highway=steps",
        _WIKI + "Tag:highway%3Dsteps",
        "map",
        "Schody spojují různé výšky, i most se zemí.",
    ),
    "osm_barrier": Authority(
        "OSM Wiki: Key:barrier",
        _WIKI + "Key:barrier",
        "map",
        "Druhy zábran: brána, turniket, závora (lift_gate), sloupek (bollard) ...",
    ),
    "osm_locked": Authority(
        "OSM Wiki: Key:locked", _WIKI + "Key:locked", "map", "Zamčená brána nebo vstup."
    ),
    "osm_zoo": Authority(
        "OSM Wiki: Tag:tourism=zoo",
        _WIKI + "Tag:tourism%3Dzoo",
        "map",
        "Zoologická zahrada; vstup do ní se obvykle platí (fee).",
    ),
    "osm_theme_park": Authority(
        "OSM Wiki: Tag:tourism=theme_park",
        _WIKI + "Tag:tourism%3Dtheme_park",
        "map",
        "Zábavní park se vstupem.",
    ),
    "osm_military": Authority(
        "OSM Wiki: Tag:landuse=military",
        _WIKI + "Tag:landuse%3Dmilitary",
        "map",
        "Vojenský prostor.",
    ),
    "osm_cemetery": Authority(
        "OSM Wiki: Tag:landuse=cemetery",
        _WIKI + "Tag:landuse%3Dcemetery",
        "map",
        "Hřbitov.",
    ),
    "osm_surface": Authority(
        "OSM Wiki: Key:surface", _WIKI + "Key:surface", "map", "Povrch cesty."
    ),
    "osm_tracktype": Authority(
        "OSM Wiki: Key:tracktype",
        _WIKI + "Key:tracktype",
        "map",
        "Kvalita polní a lesní cesty (grade1 zpevněná až grade5 měkká).",
    ),
    "osm_width": Authority(
        "OSM Wiki: Key:width", _WIKI + "Key:width", "map", "Šířka cesty v metrech."
    ),
    "osm_green": Authority(
        "OSM Wiki: Map features (leisure, landuse, natural)",
        _WIKI + "Map_features",
        "map",
        "Parky, lesy, louky a další zeleň.",
    ),
    "cz_361_2000_s35": Authority(
        "Zákon č. 361/2000 Sb., o provozu na pozemních komunikacích, § 35",
        "https://www.zakonyprolidi.cz/cs/2000-361#p35",
        "law",
        "Dálnici a silnici pro motorová vozidla smějí užívat jen motorová vozidla (s nejvyšší "
        "dovolenou rychlostí aspoň 80 km/h); chodci na ni nesmějí.",
    ),
    "owner_2026_12_16": Authority(
        "Požadavek majitele (16. 12. 2026)",
        "docs/NAPOTOM.md",
        "owner",
        "Žádné malé smyčky po pěšinách (není poznat odchozí a příchozí cesta); okruh kolem "
        "rozeznatelného místa (rybník) je v pořádku; nikdy do placeného nebo zavřeného areálu; "
        "žádný skok mezi úrovněmi u mostu a dálnice.",
    ),
    "owner_2026_12_18": Authority(
        "Rozhodnutí majitele (18. 12. 2026)",
        "docs/NAPOTOM.md",
        "owner",
        "Přebíhat se dá všechno kromě dálnice, auta si běžec hlídá sám.",
    ),
}


def _own(note: str) -> RuleSource:
    return RuleSource((), note)


RULE_SOURCES: dict[str, RuleSource] = {
    # ------------------------------------------------------------ rules.py: access
    "rules.FOOT_ALLOWED": RuleSource(
        ("osm_foot", "osm_access"),
        "Hodnoty foot, které chodce výslovně pouštějí; foot má přednost před access.",
    ),
    "rules.FOOT_CLOSED": RuleSource(("osm_foot",), "foot=no a foot=private chodce nepouští."),
    "rules.ACCESS_CLOSED": RuleSource(
        ("osm_access",), "access=no, private, permit (jen s povolením) a military nikoho nepouští."
    ),
    "rules.ACCESS_RESTRICTED": RuleSource(
        ("osm_access",),
        "customers a delivery: jen zákazníci a zásobování. Že je to jen dražší a ne zakázané, "
        "je náš úsudek: chodce tam obvykle nikdo nevyhodí.",
    ),
    "rules.NON_WALKABLE_HIGHWAYS": RuleSource(
        ("cz_361_2000_s35", "osm_cz_highway", "osm_highway"),
        "Dálnice a silnice pro motorová vozidla (motorway, trunk a jejich nájezdy) chodcům "
        "zakazuje zákon; raceway, proposed, construction, abandoned, razed nejsou podle wiki "
        "cesty v provozu.",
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
        "Nájezd na dálnici je součást dálnice; přejít jen na vyznačeném přechodu nebo semaforu. "
        "Vzdálenost 40 m je náš úsudek.",
    ),
    "rules.RESTRICTED_COST_FACTOR": _own(
        "Čtyřnásobná cena: okruh tudy vede, jen když jinudy nejde."
    ),
    # ------------------------------------------------------------ rules.py: areas
    "rules.CLOSED_TOURISM": RuleSource(
        ("osm_zoo", "osm_theme_park", "osm_fee", "owner_2026_12_16"),
        "ZOO, zábavní park a akvárium mají kontrolovaný placený vstup; uzavřené, pokud nemají "
        "fee=no nebo veřejný přístup.",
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
    "rules.NEVER_AREA_AMENITY": _own(
        "Parkoviště nikdy: jejich fee a access platí pro auta, ne pro chodce."
    ),
    "rules.PUBLIC_STREETS": _own(
        "Obrys areálu bývá kreslen středem ulice kolem něj; veřejnou ulici (residential a "
        "výše) proto areál nikdy neuzavře."
    ),
    "rules.AREA_INSIDE_SHARE": _own(
        "Cesta je v areálu, když v něm leží víc než polovina její délky."
    ),
    "rules.AREA_INSET_M": _own("Obrys se zmenší o 5 m, aby cesta podél plotu nebyla uvnitř."),
    "rules.BLOCKING_BARRIERS": RuleSource(
        ("osm_barrier", "osm_locked", "osm_access"),
        "Brány, turnikety, vchody, zdi a ploty zastaví chodce, když jsou zamčené, placené "
        "nebo access/foot říká ne. Závory (lift_gate) a sloupky (bollard) zastaví jen auta.",
    ),
    # ------------------------------------------------------------ rules.py: levels
    "rules.LEVEL_CONNECTORS": RuleSource(
        ("osm_steps", "osm_layer"), "Schody a výtahy spojují úrovně kdekoli."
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
    "rules.THROUGH_MAX_COS": _own(
        "Dva kusy mostu se v uzlu navazují (uzel je uprostřed mostu), když z něj vedou "
        "aspoň o 120° od sebe; ostřejší úhel znamená dva mosty z jednoho předmostí."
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
    "route_check.THIN_ROUNDNESS": _own(
        "Tenká smyčka: kruhovitost 4πA/L² pod 0,2 (kruh má 1, čtverec 0,79)."
    ),
    "route_check.SELF_NEAR_M": _own(
        "Stopa se vrací k sobě, když je do 25 m od místa, kudy už vedla (šířka ulice)."
    ),
    "route_check.SELF_MIN_GAP_M": _own(
        "Návrat se počítá až po 150 m, aby se nepočítala obyčejná zatáčka."
    ),
    # ------------------------------------------------------------ config.py: suitability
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
    "config.GREEN_TAGS": RuleSource(("osm_green",), "Co se počítá za zeleň."),
    "config.PATH_WIDTH_ESTIMATES": RuleSource(
        ("osm_width", "osm_highway"),
        "Odhad šířky, když ji mapa nemá; čísla jsou náš úsudek.",
    ),
    "config.TRACK_WIDTH_BY_TRACKTYPE": RuleSource(
        ("osm_tracktype", "osm_width"), "Odhad šířky polní cesty podle kvality; čísla jsou náš."
    ),
}


def as_markdown() -> str:
    lines = [
        "# Zdroje pravidel tras",
        "",
        "Vygenerováno z `src/garmin_routes/rule_sources.py` "
        "(`uv run python -m garmin_routes.rule_sources`). Pravidlo bez zdroje je **vlastní "
        "úsudek**.",
        "",
        "## Pravidla",
        "",
        "| Pravidlo | Zdroj | Poznámka |",
        "|---|---|---|",
    ]
    for rule, source in RULE_SOURCES.items():
        names = (
            ", ".join(f"[{AUTHORITIES[a].name}]({AUTHORITIES[a].url})" for a in source.authorities)
            or "**vlastní úsudek**"
        )
        lines.append(f"| `{rule}` | {names} | {source.note} |")
    lines += ["", "## Autority", "", "| Autorita | Druh | Proč |", "|---|---|---|"]
    for authority in AUTHORITIES.values():
        lines.append(
            f"| [{authority.name}]({authority.url}) | {authority.kind} | {authority.why} |"
        )
    lines += [
        "",
        "## Zatím nevyužité",
        "",
        "- Značení KČT (Klub českých turistů, https://kct.cz): značené turistické trasy jsou v "
        "OSM jako relace `route=hiking` s `osmc:symbol`. Plánovač je zatím nepoužívá; mohly by "
        "zlevnit značené cesty v profilu příroda.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    print(as_markdown())
