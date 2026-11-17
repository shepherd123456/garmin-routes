"""Interactive Folium HTML map export for generated running loops."""
from __future__ import annotations

import html
from collections.abc import Sequence
from pathlib import Path

import folium

from garmin_routes.config import LoopProfile
from garmin_routes.loops import LoopResult
from garmin_routes.models import Coordinate

_PROFILE_COLORS: dict[LoopProfile, str] = {
    LoopProfile.NATURE: "#2e7d32",
    LoopProfile.MIXED: "#1565c0",
    LoopProfile.FAR: "#c62828",
}

_REFERRER_META_TAG = '<meta name="referrer" content="strict-origin-when-cross-origin">'

_OPENTOPOMAP_ATTRIBUTION = (
    'Map data: &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> '
    'contributors, <a href="http://viewfinderpanoramas.org">SRTM</a> | '
    'Map style: &copy; <a href="https://opentopomap.org">OpenTopoMap</a> '
    '(<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC-BY-SA</a>)'
)

_ESRI_IMAGERY_ATTRIBUTION = (
    "Tiles &copy; Esri &mdash; Source: Esri, i-cubed, USDA, USGS, AEX, GeoEye, "
    "Getmapping, Aerogrid, IGN, IGP, UPR-EGP, and the GIS User Community"
)


def _popup_html(res: LoopResult) -> str:
    file_escaped = html.escape(res.file_name)
    profile_escaped = html.escape(res.profile.value)
    return (
        f"<div style='font-family: sans-serif; font-size: 13px; min-width: 190px;'>"
        f"<b>{file_escaped}</b><br>"
        f"Profile: <b>{profile_escaped}</b><br>"
        f"Length: {res.length_km:.2f} km<br>"
        f"Green: {res.green_share_pct:.1f}%<br>"
        f"Unpaved: {res.unpaved_share_pct:.1f}%<br>"
        f"Max distance: {res.max_distance_from_start_km:.2f} km<br>"
        f"Overlap: {res.overlap_pct:.1f}%"
        f"</div>"
    )


def write_loops_map(
    out_path: Path | str,
    start: Coordinate,
    results: Sequence[LoopResult],
) -> Path:
    """Write an interactive Folium HTML map with layered loops and metrics popups."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    fmap = folium.Map(
        location=[start.lat, start.lon],
        zoom_start=13,
        tiles=None,
    )
    fmap.get_root().header.add_child(folium.Element(_REFERRER_META_TAG))

    folium.TileLayer(
        "OpenStreetMap",
        name="OpenStreetMap",
        overlay=False,
        show=True,
    ).add_to(fmap)
    folium.TileLayer(
        tiles="https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
        attr=_OPENTOPOMAP_ATTRIBUTION,
        name="OpenTopoMap",
        max_zoom=17,
        overlay=False,
        show=False,
    ).add_to(fmap)
    folium.TileLayer(
        "CartoDB positron",
        name="CartoDB Positron",
        overlay=False,
        show=False,
    ).add_to(fmap)
    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr=_ESRI_IMAGERY_ATTRIBUTION,
        name="Esri World Imagery",
        overlay=False,
        show=False,
    ).add_to(fmap)

    folium.Marker(
        location=[start.lat, start.lon],
        tooltip="Start / Finish",
        popup=folium.Popup(
            f"<b>Start / Finish</b><br>{start.lat:.5f}, {start.lon:.5f}",
            max_width=220,
        ),
        icon=folium.Icon(color="black", icon="play", prefix="fa"),
    ).add_to(fmap)

    groups: dict[LoopProfile, folium.FeatureGroup] = {}
    for profile in LoopProfile:
        if any(r.profile == profile for r in results):
            group = folium.FeatureGroup(name=profile.value, show=True)
            group.add_to(fmap)
            groups[profile] = group

    all_lats: list[float] = [start.lat]
    all_lons: list[float] = [start.lon]

    for res in results:
        coords = [(pt.lat, pt.lon) for pt in res.route.track]
        if not coords:
            continue
        all_lats.extend(pt.lat for pt in res.route.track)
        all_lons.extend(pt.lon for pt in res.route.track)

        color = _PROFILE_COLORS.get(res.profile, "#424242")
        tooltip = f"{res.file_name} ({res.length_km:.2f} km)"
        folium.PolyLine(
            locations=coords,
            color=color,
            weight=4,
            opacity=0.85,
            tooltip=tooltip,
            popup=folium.Popup(_popup_html(res), max_width=280),
        ).add_to(groups[res.profile])

    folium.LayerControl(collapsed=False).add_to(fmap)
    fmap.fit_bounds([[min(all_lats), min(all_lons)], [max(all_lats), max(all_lons)]])
    fmap.save(str(target))
    return target
