"""GPX 1.1 file writer using gpxpy."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import gpxpy.gpx

from garmin_routes.models import Route

GPX_NS = "http://www.topografix.com/GPX/1/1"


class GpxExporter:
    """Serializes Route instances into GPX 1.1 XML files."""

    def __init__(self, creator: str = "garmin-routes") -> None:
        self._creator = creator

    def write(
        self,
        path: Path | str,
        name: str,
        route: Route,
        description: str | None = None,
    ) -> Path:
        """Write route waypoints and track points to a GPX file."""
        out_path = Path(path)

        gpx = gpxpy.gpx.GPX()
        gpx.creator = self._creator
        gpx.name = name
        gpx.time = dt.datetime.now(dt.timezone.utc)
        if description:
            gpx.description = description

        for wp in route.waypoints:
            gpx.waypoints.append(
                gpxpy.gpx.GPXWaypoint(
                    latitude=round(wp.coord.lat, 6),
                    longitude=round(wp.coord.lon, 6),
                    name=wp.name,
                )
            )

        track = gpxpy.gpx.GPXTrack(name=name, description=description)
        gpx.tracks.append(track)
        segment = gpxpy.gpx.GPXTrackSegment()
        track.segments.append(segment)

        for pt in route.track:
            segment.points.append(
                gpxpy.gpx.GPXTrackPoint(
                    latitude=round(pt.lat, 6),
                    longitude=round(pt.lon, 6),
                )
            )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(gpx.to_xml(version="1.1"), encoding="utf-8")
        return out_path
