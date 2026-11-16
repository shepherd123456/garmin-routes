"""OpenStreetMap Overpass API client and NetworkX graph loader."""
from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import networkx as nx
import requests

from new_app.config import OVERPASS_ENDPOINTS, USER_AGENT
from new_app.exceptions import OverpassError
from new_app.geometry import haversine
from new_app.models import Coordinate

logger = logging.getLogger(__name__)


class OverpassClient:
    """HTTP client for downloading walkable street networks from Overpass API."""

    def __init__(
        self,
        endpoints: Sequence[str] = OVERPASS_ENDPOINTS,
        session: requests.Session | None = None,
        user_agent: str = USER_AGENT,
        timeout_s: float = 180.0,
    ) -> None:
        self._endpoints = tuple(endpoints)
        self._session = session or requests.Session()
        self._session.headers.setdefault("User-Agent", user_agent)
        self._timeout_s = timeout_s

    def fetch_walkable_area(self, center: Coordinate, radius_m: int) -> dict[str, Any]:
        """Download walkable ways around center within radius_m meters."""
        query = (
            f'[out:json][timeout:120];way(around:{radius_m},{center.lat},{center.lon})["highway"]'
            '["highway"!~"^(motorway|motorway_link|trunk|trunk_link|proposed|construction|raceway|bus_guideway)$"]'
            '["foot"!="no"]["access"!~"^(private|no)$"];out geom;'
        )
        last_exc: Exception | None = None
        for url in self._endpoints:
            try:
                response = self._session.post(url, data={"data": query}, timeout=self._timeout_s)
                response.raise_for_status()
                return response.json()
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("Overpass %s failed: %s", url, exc)
        raise OverpassError(f"Overpass nedostupny: {last_exc}")


class OsmGraphLoader:
    """Loads and parses Overpass JSON data into a NetworkX graph."""

    def __init__(self, client: OverpassClient | None = None) -> None:
        self._client = client or OverpassClient()

    @staticmethod
    def parse(data: dict[str, Any]) -> nx.Graph:
        """Parse an Overpass JSON payload into an undirected NetworkX graph."""
        graph = nx.Graph()
        for el in data.get("elements", []):
            if el.get("type") != "way" or "geometry" not in el:
                continue
            ids = el.get("nodes", [])
            geo = el["geometry"]
            if len(ids) != len(geo):
                continue

            highway = el.get("tags", {}).get("highway", "")
            for node_id, pt in zip(ids, geo):
                graph.add_node(node_id, x=pt["lon"], y=pt["lat"])

            for (a, ga), (b, gb) in zip(zip(ids, geo), zip(ids[1:], geo[1:])):
                length_m = haversine(
                    Coordinate(ga["lat"], ga["lon"]),
                    Coordinate(gb["lat"], gb["lon"]),
                )
                if not graph.has_edge(a, b) or length_m < graph[a][b]["length"]:
                    graph.add_edge(a, b, length=length_m, highway=highway)
        return graph

    def load(self, center: Coordinate, radius_m: int, cache_path: Path | str | None = None) -> nx.Graph:
        """Load the street graph from cache or fetch it from Overpass."""
        cache = Path(cache_path) if cache_path else None
        if cache and cache.exists():
            logger.info("Nacitam mapu z cache: %s", cache)
            with cache.open(encoding="utf-8") as fh:
                return self.parse(json.load(fh))

        logger.info("Stahuji pesi sit (okruh %d m), muze trvat az minutu...", radius_m)
        data = self._client.fetch_walkable_area(center, radius_m)
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with cache.open("w", encoding="utf-8") as fh:
                json.dump(data, fh)
        return self.parse(data)
