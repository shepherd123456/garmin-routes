"""GPX 1.1 file writer."""
from __future__ import annotations

import datetime as dt
import xml.etree.ElementTree as ET
from pathlib import Path

from new_app.models import Route

GPX_NS = "http://www.topografix.com/GPX/1/1"


class GpxExporter:
    """Serializes Route instances into GPX 1.1 XML files."""

    def __init__(self, creator: str = "new-app") -> None:
        self._creator = creator

    def write(self, path: Path | str, name: str, route: Route) -> Path:
        """Write route waypoints and track points to a GPX file."""
        out_path = Path(path)
        ET.register_namespace("", GPX_NS)

        gpx = ET.Element(f"{{{GPX_NS}}}gpx", {"version": "1.1", "creator": self._creator})
        meta = ET.SubElement(gpx, f"{{{GPX_NS}}}metadata")
        ET.SubElement(meta, f"{{{GPX_NS}}}name").text = name
        ET.SubElement(meta, f"{{{GPX_NS}}}time").text = (
            dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        )

        for wp in route.waypoints:
            wpt = ET.SubElement(
                gpx,
                f"{{{GPX_NS}}}wpt",
                {"lat": f"{wp.coord.lat:.6f}", "lon": f"{wp.coord.lon:.6f}"},
            )
            ET.SubElement(wpt, f"{{{GPX_NS}}}name").text = wp.name

        trk = ET.SubElement(gpx, f"{{{GPX_NS}}}trk")
        ET.SubElement(trk, f"{{{GPX_NS}}}name").text = name
        seg = ET.SubElement(trk, f"{{{GPX_NS}}}trkseg")
        for pt in route.track:
            ET.SubElement(
                seg,
                f"{{{GPX_NS}}}trkpt",
                {"lat": f"{pt.lat:.6f}", "lon": f"{pt.lon:.6f}"},
            )

        tree = ET.ElementTree(gpx)
        ET.indent(tree, space="  ")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tree.write(out_path, encoding="utf-8", xml_declaration=True)
        return out_path
