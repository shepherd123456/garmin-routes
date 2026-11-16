#!/usr/bin/env python3
"""olomouc_route_lite.py - GPX trasa pro Garmin fenix 6 Pro, bezi i v Termuxu (Android).
Potrebuje jen Python + networkx (zadny osmnx/geopandas). Mapu stahuje primo z Overpass API.

    pkg install python && pip install networkx
    python olomouc_route_lite.py --preset centrum --target-km 8 -o olomouc.gpx
    python olomouc_route_lite.py --start "Horní náměstí, Olomouc" -w "49.5925,17.2661" -w "Bezručovy sady, Olomouc"
    python olomouc_route_lite.py --selftest
"""
from __future__ import annotations
import argparse, datetime as dt, json, math, os, re, sys, tempfile, time
import urllib.parse, urllib.request
import xml.etree.ElementTree as ET
import networkx as nx

DEFAULT_START = "Horní náměstí, Olomouc"
PRESETS = {
    "centrum": ["Dolní náměstí, Olomouc", "Katedrála svatého Václava, Olomouc", "Bezručovy sady, Olomouc",
                "Smetanovy sady, Olomouc", "Korunní pevnůstka, Olomouc", "Rudolfova alej, Olomouc"],
    "parky": ["Smetanovy sady, Olomouc", "Bezručovy sady, Olomouc", "Rozárium, Olomouc", "Botanická zahrada, Olomouc"],
}
QUIET = {"pedestrian": .75, "footway": .80, "path": .85, "cycleway": .80, "track": .90, "living_street": .95,
         "residential": 1.0, "unclassified": 1.0, "service": 1.1, "tertiary": 1.25, "tertiary_link": 1.25,
         "secondary": 1.7, "secondary_link": 1.7, "primary": 2.2, "primary_link": 2.2, "steps": 1.6, "corridor": 1.5}
COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")
UA = {"User-Agent": "olomouc_route_lite/1.0 (personal GPX tool)"}
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]


def haversine(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742000.0 * math.asin(math.sqrt(a))


def path_length_m(pts):
    return sum(haversine(a[1], a[0], b[1], b[0]) for a, b in zip(pts, pts[1:]))


def simplify_rdp(points, tol_m):
    if len(points) < 3:
        return points
    kx, ky = 111320.0 * math.cos(math.radians(points[0][1])), 110540.0
    xy = [(p[0] * kx, p[1] * ky) for p in points]

    def dist(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        if dx == 0 and dy == 0:
            return math.hypot(p[0] - a[0], p[1] - a[1])
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i, j = stack.pop()
        dmax, idx = 0.0, None
        for k in range(i + 1, j):
            d = dist(xy[k], xy[i], xy[j])
            if d > dmax:
                dmax, idx = d, k
        if idx is not None and dmax > tol_m:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(points, keep) if k]


# ---------------- graf z Overpass JSON ----------------
def parse_overpass(data):
    G = nx.Graph()
    for el in data.get("elements", []):
        if el.get("type") != "way" or "geometry" not in el or len(el["nodes"]) != len(el["geometry"]):
            continue
        hw = el.get("tags", {}).get("highway", "")
        ids, geo = el["nodes"], el["geometry"]
        for n, g in zip(ids, geo):
            G.add_node(n, x=g["lon"], y=g["lat"])
        for (a, ga), (b, gb) in zip(zip(ids, geo), zip(ids[1:], geo[1:])):
            ln = haversine(ga["lat"], ga["lon"], gb["lat"], gb["lon"])
            if not G.has_edge(a, b) or ln < G[a][b]["length"]:
                G.add_edge(a, b, length=ln, highway=hw)
    return G


def query_overpass(lat, lon, radius):
    q = (f'[out:json][timeout:120];way(around:{radius},{lat},{lon})["highway"]'
         '["highway"!~"^(motorway|motorway_link|trunk|trunk_link|proposed|construction|raceway|bus_guideway)$"]'
         '["foot"!="no"]["access"!~"^(private|no)$"];out geom;')
    last = None
    for url in OVERPASS:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(), headers=UA)
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except Exception as exc:  # noqa: BLE001
            last = exc
            print(f"  ! Overpass {url}: {exc}", file=sys.stderr)
    raise RuntimeError(f"Overpass nedostupny: {last}")


def load_graph(center, radius, cache):
    if cache and os.path.exists(cache):
        print(f"Nacitam mapu z cache: {cache}")
        with open(cache, encoding="utf-8") as f:
            return parse_overpass(json.load(f))
    print(f"Stahuji pesi sit (okruh {radius} m), muze trvat az minutu...")
    data = query_overpass(*center, radius)
    if cache:
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(data, f)
    return parse_overpass(data)


def geocode(query):
    m = COORD_RE.match(query)
    if m:
        return float(m.group(1)), float(m.group(2))
    try:
        time.sleep(1.1)
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": query, "format": "json", "limit": 1, "countrycodes": "cz"})
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            res = json.load(r)
        if not res:
            raise ValueError("nic nenalezeno")
        return float(res[0]["lat"]), float(res[0]["lon"])
    except Exception as exc:  # noqa: BLE001
        print(f"  ! Nepodarilo se najit '{query}': {exc}", file=sys.stderr)
        return None


# ---------------- routing ----------------
def add_costs(G, mode):
    for _, _, d in G.edges(data=True):
        d["cost"] = d["length"] * (1.0 if mode == "shortest" else QUIET.get(d["highway"], 1.1))


def nearest_node(G, lat, lon):
    best, bd = None, float("inf")
    for n, d in G.nodes(data=True):
        x = haversine(lat, lon, d["y"], d["x"])
        if x < bd:
            best, bd = n, x
    return best, bd


def route_through(G, nodes, weight="cost"):
    pts = []
    for a, b in zip(nodes, nodes[1:]):
        if a == b:
            continue
        for n in nx.shortest_path(G, a, b, weight=weight):
            p = (G.nodes[n]["x"], G.nodes[n]["y"])
            if not pts or pts[-1] != p:
                pts.append(p)
    return pts


def select_waypoints(G, start, wp_nodes, target_m):
    def plen(a, b):
        try:
            return nx.shortest_path_length(G, a, b, weight="length")
        except nx.NetworkXNoPath:
            return float("inf")
    remaining, chosen, cur, used = list(wp_nodes), [], start, 0.0
    while remaining:
        remaining.sort(key=lambda n: plen(cur, n))
        fit = [n for n in remaining if used + plen(cur, n) + plen(n, start) <= target_m]
        if not fit:
            break
        nxt = fit[0]
        used += plen(cur, nxt)
        chosen.append(nxt)
        remaining.remove(nxt)
        cur = nxt
    return chosen


def order_greedy(G, start, nodes):
    rem, order, cur = list(nodes), [], start
    while rem:
        rem.sort(key=lambda n: haversine(G.nodes[cur]["y"], G.nodes[cur]["x"], G.nodes[n]["y"], G.nodes[n]["x"]))
        cur = rem.pop(0)
        order.append(cur)
    return order


def build_route(G, start_ll, wps_ll, mode="quiet", target_km=None, reorder=True, max_points=3000):
    add_costs(G, mode)
    s, d0 = nearest_node(G, *start_ll)
    if d0 > 300:
        print(f"  ! Start je {d0:.0f} m od nejblizsi cesty.", file=sys.stderr)
    named = {}
    for name, ll in wps_ll:
        n, d = nearest_node(G, *ll)
        if d > 300:
            print(f"  ! '{name}' je {d:.0f} m od nejblizsi cesty - preskakuji.", file=sys.stderr)
            continue
        named[n] = name
    nodes = list(named)
    if target_km:
        nodes = select_waypoints(G, s, nodes, target_km * 1000.0)
    elif reorder:
        nodes = order_greedy(G, s, nodes)
    track = route_through(G, [s] + nodes + [s])
    length = path_length_m(track)
    tol = 1.0
    while len(track) > max_points and tol < 20:
        track = simplify_rdp(track, tol)
        tol += 1.0
    wp = [("Start/Cil", (G.nodes[s]["x"], G.nodes[s]["y"]))] + [(named[n], (G.nodes[n]["x"], G.nodes[n]["y"])) for n in nodes]
    return track, wp, length


def write_gpx(path, name, track, waypoints):
    ns = "http://www.topografix.com/GPX/1/1"
    ET.register_namespace("", ns)
    gpx = ET.Element(f"{{{ns}}}gpx", {"version": "1.1", "creator": "olomouc_route_lite.py"})
    meta = ET.SubElement(gpx, f"{{{ns}}}metadata")
    ET.SubElement(meta, f"{{{ns}}}name").text = name
    ET.SubElement(meta, f"{{{ns}}}time").text = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for wn, (lon, lat) in waypoints:
        w = ET.SubElement(gpx, f"{{{ns}}}wpt", {"lat": f"{lat:.6f}", "lon": f"{lon:.6f}"})
        ET.SubElement(w, f"{{{ns}}}name").text = wn
    trk = ET.SubElement(gpx, f"{{{ns}}}trk")
    ET.SubElement(trk, f"{{{ns}}}name").text = name
    seg = ET.SubElement(trk, f"{{{ns}}}trkseg")
    for lon, lat in track:
        ET.SubElement(seg, f"{{{ns}}}trkpt", {"lat": f"{lat:.6f}", "lon": f"{lon:.6f}"})
    tree = ET.ElementTree(gpx)
    ET.indent(tree, space="  ")
    tree.write(path, encoding="utf-8", xml_declaration=True)


# ---------------- selftest (bez internetu): falesna odpoved Overpass ----------------
def _fake_overpass(n=15, step=0.0009, lat0=49.5938, lon0=17.2509):
    pos = lambda i, j: (lat0 + (i - n // 2) * step, lon0 + (j - n // 2) * step * 1.55)
    els, wid = [], 1
    def way(cells, hw):
        nonlocal wid
        wid += 1
        els.append({"type": "way", "id": wid, "nodes": [i * 100 + j + 1 for i, j in cells],
                    "geometry": [dict(zip(("lat", "lon"), pos(i, j))) for i, j in cells],
                    "tags": {"highway": hw}})
    for i in range(n):
        way([(i, j) for j in range(n)], "primary" if i == 7 else "residential")
    for j in range(n):
        way([(i, j) for i in range(n)], "footway" if j == 3 else "residential")
    return {"elements": els}, pos


def selftest():
    data, pos = _fake_overpass()
    G = lambda: parse_overpass(json.loads(json.dumps(data)))
    ll = lambda i, j: pos(i, j)
    start = ll(7, 7)
    wps = [("A", ll(2, 3)), ("B", ll(12, 11)), ("C", ll(12, 3))]
    track, wp, length = build_route(G(), start, wps)
    assert track[0] == track[-1] and length > 1000 and len(wp) == 4
    t2, wp2, len2 = build_route(G(), start, wps, target_km=3.5)
    assert 1 <= len(wp2) - 1 < 3, len(wp2)
    assert len2 <= 3500 * 1.35, len2
    t3, wp3, len3 = build_route(G(), start, wps, target_km=0.5)
    assert len3 == 0 and len(wp3) == 1  # nic se nevejde -> main() to ohlasi
    def share(mode):
        t, _, _ = build_route(G(), ll(7, 1), [("X", ll(7, 13))], mode=mode)
        row = pos(7, 0)[0]
        return sum(abs(la - row) < 1e-7 for _, la in t) / len(t)
    sq, ss = share("quiet"), share("shortest")
    assert sq < ss, (sq, ss)
    out = os.path.join(tempfile.mkdtemp(), "t.gpx")
    write_gpx(out, "Selftest", track, wp)
    root = ET.parse(out).getroot()
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    assert len(root.findall(".//g:trkpt", ns)) == len(track) and len(root.findall("g:wpt", ns)) == 4
    s = simplify_rdp(track, 5.0)
    assert s[0] == track[0] and s[-1] == track[-1]
    assert geocode("49.59, 17.26") == (49.59, 17.26)
    print(f"SELFTEST OK | kruh {length/1000:.2f} km | cil 3.5 -> {len2/1000:.2f} km, mist {len(wp2)-1} | "
          f"primary quiet {sq:.2f} vs shortest {ss:.2f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=DEFAULT_START)
    ap.add_argument("-w", "--waypoint", action="append", default=[])
    ap.add_argument("--preset", choices=sorted(PRESETS))
    ap.add_argument("--target-km", type=float)
    ap.add_argument("--mode", choices=["quiet", "shortest"], default="quiet")
    ap.add_argument("--keep-order", action="store_true")
    ap.add_argument("--radius", type=int, default=5000)
    ap.add_argument("--cache", default="olomouc_osm.json")
    ap.add_argument("--name")
    ap.add_argument("-o", "--out", default="trasa.gpx")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest() or 0
    queries = (PRESETS[a.preset] if a.preset else []) + a.waypoint
    if not queries:
        ap.error("zadej --preset nebo aspon jedno -w MISTO")
    if a.keep_order and a.target_km:
        ap.error("--keep-order nelze s --target-km")
    print("Hledam souradnice mist...")
    start = geocode(a.start)
    if not start:
        return print("Start nenalezen.", file=sys.stderr) or 1
    wps = []
    for q in queries:
        ll = geocode(q)
        if ll:
            wps.append((q.split(",")[0].strip(), ll))
            print(f"  OK  {q} -> {ll[0]:.5f}, {ll[1]:.5f}")
    if not wps:
        return print("Zadne misto nenalezeno.", file=sys.stderr) or 1
    G = load_graph(start, a.radius, a.cache)
    print(f"Graf: {G.number_of_nodes()} uzlu, {G.number_of_edges()} hran")
    track, wp, length = build_route(G, start, wps, a.mode, a.target_km, not a.keep_order)
    if length < 100:
        return print("Nic se nevesllo do --target-km. Zvys ho.", file=sys.stderr) or 1
    write_gpx(a.out, a.name or f"Olomouc {length/1000:.1f} km", track, wp)
    print(f"\nHotovo: {a.out} | {length/1000:.2f} km | bodu {len(track)} | mist {len(wp)-1}")
    return 0


if __name__ == "__main__":
    sys.exit(main())