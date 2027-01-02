"""What a runner may use: every decision about access, closed areas and levels, from tags.

The map tiles keep raw tags and outlines; these rules are applied when a graph is built from
them, so changing a rule needs no rebuild of the tiles. Bump RULES_VERSION with every change
that alters a graph: cached graphs carry it.

Hard rules remove a way; soft rules ("restricted") only make it expensive, so a loop goes there
when nothing else leads through.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

RULES_VERSION = 5

# Cost multiplier of a restricted edge (customers only, a cemetery, a garden with opening hours,
# the mouth of a motorway slip road).
RESTRICTED_COST_FACTOR = 4.0
# An edge is inside an area when more than this share of its length lies in the area's outline
# shrunk by AREA_INSET_M (outlines are often drawn along the middle of the street around them).
AREA_INSIDE_SHARE = 0.5
# A closed area also shuts an edge with a longer stretch inside than this (metres), however long
# the edge is, and a stretch goes on over the junctions of one way: cutting a corner is fine,
# running through a zoo is not.
AREA_INSIDE_MAX_M = 100.0
AREA_INSET_M = 5.0
# A motorway slip road may be crossed on the level only at a marked crossing or signals this near.
SLIP_ROAD_CROSSING_NEAR_M = 40.0
MAX_LEVEL = 15
# Two pieces of a bridge or tunnel that meet at a node continue each other (the node is in the
# middle of the structure) when they leave it this far apart: cosine of the angle at most this.
# Pieces that leave side by side fork from one abutment, and the ground joins them there.
THROUGH_MAX_COS = -0.5
# A bridge may bend at the node, up to a right angle: cosine at most this, when the pieces are
# the same road and a way on another level runs through the node between them.
BENT_THROUGH_MAX_COS = 0.0

# A small loop around a pond is fine: the runner recognises it (owner, 18. 12. 2026). It is
# around the water when water covers at least this share of the area the loop encloses.
WATER_LOOP_SHARE = 0.3
# Standing water a runner recognises: natural=water, unless water=* says it flows.
WATER_NATURAL = frozenset({"water"})
WATER_LANDUSE = frozenset({"reservoir", "basin"})
FLOWING_WATER = frozenset({"river", "stream", "canal", "ditch", "drain", "wastewater", "rapids"})
# Marked trails (in Czechia the trails of KČT) are route relations; their ways are cheaper in
# the nature and mixed profiles (factors in config.MARKED_TRAIL_COST_FACTOR).
TRAIL_ROUTES = frozenset({"hiking", "foot"})

# States inside the area without checks at internal borders (ISO 3166-1 alpha-2): 25 EU states
# (all but Ireland and Cyprus) and Iceland, Liechtenstein, Norway, Switzerland. A border between
# two of them may be crossed anywhere; any other border only at a border crossing point.
SCHENGEN_STATES = frozenset(
    "AT BE BG CH CZ DE DK EE ES FI FR GR HR HU IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK".split()
)
# States whose every land neighbour is in the area: no external land border to walk over by mistake.
INNER_STATES = frozenset("AT BE CH CZ DE DK LI LU NL PT".split())
# Roughly where they are (west, south, east, north), the European mainland part only: a country
# code sent with a start counts only inside its box. The boxes reach into the neighbours, but each
# stays over 100 km away from every external land border (own judgement, tests/test_borders.py).
INNER_STATE_BOXES: dict[str, tuple[float, float, float, float]] = {
    "AT": (9.5, 46.3, 17.2, 49.1),
    "BE": (2.5, 49.4, 6.5, 51.6),
    "CH": (5.9, 45.8, 10.5, 47.9),
    "CZ": (12.0, 48.5, 18.9, 51.1),
    "DE": (5.8, 47.2, 15.1, 55.1),
    "DK": (8.0, 54.5, 15.3, 57.8),
    "LI": (9.4, 47.0, 9.7, 47.3),
    "LU": (5.7, 49.4, 6.6, 50.2),
    "NL": (3.3, 50.7, 7.3, 53.6),
    "PT": (-9.6, 36.9, -6.1, 42.2),
}
BORDER_CONTROL_BARRIERS = frozenset({"border_control"})
# An external border is crossed at a crossing point when the line is met this near to it.
BORDER_CONTROL_NEAR_M = 50.0

FOOT_ALLOWED = frozenset({"yes", "designated", "permissive", "official", "destination"})
FOOT_CLOSED = frozenset({"no", "private"})
ACCESS_CLOSED = frozenset({"no", "private", "permit", "military", "emergency"})
ACCESS_RESTRICTED = frozenset({"customers", "delivery"})
NON_WALKABLE_HIGHWAYS = frozenset(
    {
        "motorway",
        "motorway_link",
        "trunk",
        "trunk_link",
        "bus_guideway",
        "busway",
        "raceway",
        "proposed",
        "construction",
        "abandoned",
        "razed",
    }
)
# Not a way to run on at all, whatever foot says: climbing gear, the inside of a building, a
# lift, a gravel bed for runaway trucks, a lay-by, the outline of a motorway service area.
UNRUNNABLE_HIGHWAYS = frozenset(
    {
        "via_ferrata",
        "corridor",
        "elevator",
        "escape",
        "emergency_bay",
        "rest_area",
        "services",
    }
)
# The two hardest grades of the SAC scale (T5, T6): climbing, ropes, glaciers.
UNRUNNABLE_SAC_SCALE = frozenset({"demanding_alpine_hiking", "difficult_alpine_hiking"})
MOTOR_ROADS = frozenset({"motorway", "motorway_link", "trunk", "trunk_link"})
MOTOR_LINKS = frozenset({"motorway_link", "trunk_link"})
# Motor roads a runner may cross on the level anywhere (never run along): all but the motorway.
CROSSABLE_MOTOR_KINDS = frozenset({"trunk", "trunk_link"})
# Public streets: an area's outline never closes them (it is drawn to the middle of the street,
# or the street simply runs through).
PUBLIC_STREETS = frozenset(
    {
        "residential",
        "living_street",
        "unclassified",
        "tertiary",
        "tertiary_link",
        "secondary",
        "secondary_link",
        "primary",
        "primary_link",
    }
)
# Ways that join levels on purpose: they may meet a bridge or a tunnel anywhere along it.
LEVEL_CONNECTORS = frozenset({"steps"})
# Bridge and tunnel kinds at ground level: side paths join them anywhere.
GROUND_BRIDGES = frozenset({"boardwalk"})
GROUND_TUNNELS = frozenset({"building_passage", "culvert", "covered", "flooded"})

# Enclosures with controlled entry: closed unless they say they are free or open.
CLOSED_TOURISM = frozenset({"zoo", "theme_park", "aquarium"})
CLOSED_LEISURE = frozenset({"water_park"})
CLOSED_LANDUSE = frozenset({"military"})
# Places that are closed when they charge or keep people out. Land as such (forest, meadow,
# farmland, a nature reserve) is not: there access=private or no mostly means vehicles.
PLACE_TOURISM = frozenset({"attraction", "museum"})
PLACE_LEISURE = frozenset(
    {
        "garden",
        "park",
        "sports_centre",
        "stadium",
        "pitch",
        "swimming_pool",
        "golf_course",
        "miniature_golf",
        "ice_rink",
        "resort",
        "track",
        "horse_riding",
    }
)
PLACE_LANDUSE = frozenset({"industrial", "construction", "railway", "quarry", "allotments"})
NEVER_AREA_AMENITY = frozenset({"parking", "parking_space", "bicycle_parking"})
# Barriers that stop a walker when access says no; the rest (lift gates, bollards, stiles,
# chains ...) keep vehicles out and let walkers by.
BLOCKING_BARRIERS = frozenset(
    {"gate", "sliding_gate", "turnstile", "full-height_turnstile", "entrance", "wall", "fence"}
)

# Tags kept in the tiles: of ways (besides what costs and names need), areas and barrier nodes.
WAY_RULE_KEYS: tuple[str, ...] = (
    "access",
    "foot",
    "fee",
    "bridge",
    "tunnel",
    "layer",
    "motorroad",
)
AREA_RULE_KEYS: tuple[str, ...] = (
    "natural",
    "water",
    "tourism",
    "leisure",
    "landuse",
    "amenity",
    "fee",
    "access",
    "foot",
    "garden:type",
    "opening_hours",
)
BARRIER_RULE_KEYS: tuple[str, ...] = ("barrier", "access", "foot", "fee", "locked")
AREA_FILTER_KEYS: tuple[str, ...] = (
    "natural",
    "tourism",
    "leisure",
    "landuse",
    "amenity",
    "fee",
    "access",
)

OPEN, RESTRICTED, CLOSED = "open", "restricted", "closed"


def tag(tags: Mapping[str, Any], key: str) -> str:
    return str(tags.get(key) or "").strip().lower()


# ---------------------------------------------------------------- ways


def could_be_walkable(tags: Mapping[str, Any]) -> bool:
    """What the tiles keep: any way a rule might ever let a runner use."""
    highway = tag(tags, "highway")
    if not highway or highway in UNRUNNABLE_HIGHWAYS:
        return False
    return highway not in NON_WALKABLE_HIGHWAYS or tag(tags, "foot") in FOOT_ALLOWED


def way_access(tags: Mapping[str, Any]) -> str:
    """OPEN, RESTRICTED or CLOSED for a runner.

    What nobody can run on and what costs money is closed whatever else is tagged; then foot
    says more than access and the kind of the road. Tiles may still hold ways that
    could_be_walkable leaves out today, so the kind is judged here again.
    """
    highway, foot = tag(tags, "highway"), tag(tags, "foot")
    if highway in UNRUNNABLE_HIGHWAYS or tag(tags, "sac_scale") in UNRUNNABLE_SAC_SCALE:
        return CLOSED
    if foot in FOOT_CLOSED or tag(tags, "fee") == "yes":
        return CLOSED
    if foot in FOOT_ALLOWED:
        return OPEN
    if highway in NON_WALKABLE_HIGHWAYS or tag(tags, "motorroad") == "yes":
        return CLOSED
    access = tag(tags, "access")
    if access in ACCESS_CLOSED:
        return CLOSED
    return RESTRICTED if access in ACCESS_RESTRICTED else OPEN


def passes_through_areas(tags: Mapping[str, Any]) -> bool:
    """A way no area closes: explicitly open to walkers, or a public street."""
    if tag(tags, "foot") in ("yes", "designated", "permissive"):
        return True
    if tag(tags, "access") in ("yes", "permissive"):
        return True
    return tag(tags, "highway") in PUBLIC_STREETS


# ---------------------------------------------------------------- areas


def area_candidate(tags: Mapping[str, Any]) -> bool:
    """What the tiles keep of areas: anything area_access may ever call closed or restricted."""
    if tags.get("building") or tags.get("parking"):
        return False
    if tag(tags, "amenity") in NEVER_AREA_AMENITY:
        return False
    return is_water_area(tags) or area_access(tags) != OPEN


def is_water_area(tags: Mapping[str, Any]) -> bool:
    """A pond, lake or reservoir: standing water a runner recognises from the shore."""
    if tag(tags, "water") in FLOWING_WATER:
        return False
    return tag(tags, "natural") in WATER_NATURAL or tag(tags, "landuse") in WATER_LANDUSE


def is_trail_relation(tags: Mapping[str, Any]) -> bool:
    """A route relation of a marked hiking or walking trail."""
    return tag(tags, "type") == "route" and tag(tags, "route") in TRAIL_ROUTES


def area_access(tags: Mapping[str, Any]) -> str:
    """CLOSED for a zoo, a paid or private place; RESTRICTED for places with closing hours."""
    foot, access, fee = tag(tags, "foot"), tag(tags, "access"), tag(tags, "fee")
    tourism, leisure = tag(tags, "tourism"), tag(tags, "leisure")
    landuse, amenity = tag(tags, "landuse"), tag(tags, "amenity")
    # Open to everybody who pays is still closed to a runner: a fee wins over access and foot.
    said_open = fee != "yes" and (
        fee == "no" or access in ("yes", "permissive") or foot in FOOT_ALLOWED
    )
    if tourism in CLOSED_TOURISM or leisure in CLOSED_LEISURE or landuse in CLOSED_LANDUSE:
        return OPEN if said_open else CLOSED
    is_place = bool(
        (amenity and amenity not in NEVER_AREA_AMENITY)
        or tourism in PLACE_TOURISM
        or leisure in PLACE_LEISURE
        or landuse in PLACE_LANDUSE
    )
    if is_place and fee == "yes":
        return CLOSED
    if is_place and foot not in FOOT_ALLOWED:
        if access in ACCESS_CLOSED:
            return CLOSED
        if access in ACCESS_RESTRICTED:
            return RESTRICTED
    if landuse == "cemetery" or amenity == "grave_yard":
        return RESTRICTED
    keeps_hours = bool(tags.get("opening_hours")) or tag(tags, "garden:type") == "botanical"
    if leisure == "garden" and keeps_hours:
        return OPEN if said_open else RESTRICTED
    return OPEN


# ---------------------------------------------------------------- barriers


def barrier_candidate(tags: Mapping[str, Any]) -> bool:
    """What the tiles keep of barrier nodes: those with any tag barrier_blocks looks at."""
    return bool(tags.get("barrier")) and (
        any(tags.get(k) for k in ("access", "foot", "fee", "locked"))
        or tag(tags, "barrier") in ("turnstile", "full-height_turnstile")
    )


def barrier_blocks(tags: Mapping[str, Any]) -> bool:
    """A barrier node closed to runners: locked, no entry on foot, paid, or a private gate."""
    barrier = tag(tags, "barrier")
    if not barrier:
        return False
    foot = tag(tags, "foot")
    if foot in FOOT_ALLOWED:
        return False
    if tag(tags, "locked") == "yes" or foot in FOOT_CLOSED or tag(tags, "fee") == "yes":
        return True
    return barrier in BLOCKING_BARRIERS and tag(tags, "access") in ACCESS_CLOSED


# ---------------------------------------------------------------- state borders


def is_internal_border(countries: Collection[str]) -> bool:
    """Both sides are known and in the Schengen area: walkers may cross anywhere."""
    return len(countries) >= 2 and SCHENGEN_STATES.issuperset(countries)


def border_control_open(tags: Mapping[str, Any]) -> bool:
    """A border crossing point whose tags say walkers may pass.

    No `foot` tag is not enough: many crossing points are for vehicles only.
    """
    return tag(tags, "barrier") in BORDER_CONTROL_BARRIERS and tag(tags, "foot") in FOOT_ALLOWED


# ---------------------------------------------------------------- levels


def structure_kind(tags: Mapping[str, Any]) -> str:
    """"bridge" or "tunnel" for a real one; "" else (a boardwalk, a passage in a building)."""
    if tag(tags, "bridge") not in ("", "no", *GROUND_BRIDGES):
        return "bridge"
    if tag(tags, "tunnel") not in ("", "no", *GROUND_TUNNELS):
        return "tunnel"
    return ""


def is_structure(tags: Mapping[str, Any]) -> bool:
    """A real bridge or tunnel (not a boardwalk or a passage through a building)."""
    return structure_kind(tags) != ""


def way_level(tags: Mapping[str, Any]) -> int:
    """Vertical level: the layer, else 1 on a bridge, -1 in a tunnel, 0 on the ground.

    layer=0 on a bridge or in a tunnel says nothing: it is not on the ground.
    """
    default = {"bridge": 1, "tunnel": -1, "": 0}[structure_kind(tags)]
    layer = tag(tags, "layer")
    if not layer:
        return default
    try:
        level = round(float(layer.replace(",", ".")))
    except (ValueError, OverflowError):
        return default
    return max(-MAX_LEVEL, min(MAX_LEVEL, level)) or default


def joins_levels(tags: Mapping[str, Any]) -> bool:
    """Steps: they meet a bridge or tunnel wherever they are drawn to."""
    return tag(tags, "highway") in LEVEL_CONNECTORS


# ---------------------------------------------------------------- motor roads


def motor_road_kind(tags: Mapping[str, Any]) -> str | None:
    """Its highway value for a road closed to walkers (MOTOR_ROADS); None otherwise.

    Tiles written before rules version 2 hold "link" for either slip road.
    """
    highway = tag(tags, "highway")
    if highway not in MOTOR_ROADS or tag(tags, "foot") in FOOT_ALLOWED:
        return None
    return highway
