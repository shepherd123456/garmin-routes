"""Vyrobi falesny "odbehnuty" zaznam z planovane trasy (GPX), aby slo vyzkouset uceni bez behani.

Pouziti (z korene projektu):
  uv run python prompts/fake_run.py planned.gpx fake_run.gpx --stop-km 4 --stop-s 40
  uv run python prompts/fake_run.py planned.gpx fake_run.gpx --stop-km 4 --stop-s 40 --skip-from-km 6 --skip-to-km 6.6

--stop-km/--stop-s   zastavka (napr. semafor) po dane vzdalenosti
--skip-from-km/--skip-to-km  vynechany usek (utvaru zkratku, simuluje obchazku)
--pace               tempo v min/km (vychozi 5.5)
"""
import argparse
import datetime as dt
import math
import xml.etree.ElementTree as ET


def hav(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12742000.0 * math.asin(math.sqrt(h))


def read_points(path):
    root = ET.parse(path).getroot()
    pts = []
    for el in root.iter():
        if el.tag.endswith("trkpt"):
            pts.append((float(el.get("lat")), float(el.get("lon"))))
    if len(pts) < 2:
        raise SystemExit("V souboru nejsou body trasy (trkpt).")
    return pts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--stop-km", type=float)
    ap.add_argument("--stop-s", type=int, default=40)
    ap.add_argument("--skip-from-km", type=float)
    ap.add_argument("--skip-to-km", type=float)
    ap.add_argument("--pace", type=float, default=5.5)
    a = ap.parse_args()

    pts = read_points(a.src)
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + hav(pts[i - 1], pts[i]))
    speed = 1000.0 / (a.pace * 60.0)

    t = dt.datetime.now(dt.timezone.utc).replace(microsecond=0) - dt.timedelta(hours=2)
    out = [(pts[0], t)]
    last = pts[0]
    stop_done = a.stop_km is None
    skipped = 0
    for i in range(1, len(pts)):
        d = cum[i]
        if a.skip_from_km is not None and a.skip_to_km is not None and a.skip_from_km * 1000 <= d < a.skip_to_km * 1000:
            skipped += 1
            continue
        t += dt.timedelta(seconds=hav(last, pts[i]) / speed)
        out.append((pts[i], t))
        last = pts[i]
        if not stop_done and d >= a.stop_km * 1000:
            for _ in range(a.stop_s):
                t += dt.timedelta(seconds=1)
                out.append((pts[i], t))
            stop_done = True

    ns = "http://www.topografix.com/GPX/1/1"
    ET.register_namespace("", ns)
    gpx = ET.Element(f"{{{ns}}}gpx", {"version": "1.1", "creator": "fake_run"})
    trk = ET.SubElement(gpx, f"{{{ns}}}trk")
    ET.SubElement(trk, f"{{{ns}}}name").text = "Falesny beh"
    seg = ET.SubElement(trk, f"{{{ns}}}trkseg")
    for (lat, lon), ts in out:
        p = ET.SubElement(seg, f"{{{ns}}}trkpt", {"lat": f"{lat:.6f}", "lon": f"{lon:.6f}"})
        ET.SubElement(p, f"{{{ns}}}time").text = ts.strftime("%Y-%m-%dT%H:%M:%SZ")
    ET.indent(ET.ElementTree(gpx), space="  ")
    ET.ElementTree(gpx).write(a.dst, encoding="utf-8", xml_declaration=True)
    print(f"Hotovo: {a.dst} | bodu {len(out)} | delka planu {cum[-1]/1000:.2f} km | "
          f"vynechano bodu {skipped} | zastavka {'ano' if a.stop_km is not None else 'ne'}")


if __name__ == "__main__":
    main()
