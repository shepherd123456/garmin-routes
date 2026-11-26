"""Synthetic graph, runs and activity files for the learning tests (no network, no map data)."""

from __future__ import annotations

import math
import random
import struct
from datetime import UTC, datetime, timedelta

import networkx as nx

LAT0, LON0 = 49.5938, 17.2509
KX = 111_320.0 * math.cos(math.radians(LAT0))
KY = 110_540.0
STEP_M = 100.0
FIT_EPOCH = datetime(1989, 12, 31, tzinfo=UTC)
RUN_START = datetime(2026, 11, 1, 8, 0, 0, tzinfo=UTC)


def lonlat(i: float, j: float) -> tuple[float, float]:
    """(lon, lat) of grid position row i, column j (100 m apart)."""
    return LON0 + j * STEP_M / KX, LAT0 + i * STEP_M / KY


def nid(i: int, j: int) -> int:
    return i * 100 + j


def make_grid(n: int = 12) -> nx.MultiDiGraph:
    """n x n grid of 100 m edges in both directions; every edge has a way_id."""
    graph = nx.MultiDiGraph(crs="epsg:4326")
    for i in range(n):
        for j in range(n):
            lon, lat = lonlat(i, j)
            graph.add_node(nid(i, j), x=lon, y=lat)
    for i in range(n):
        for j in range(n):
            for di, dj in ((0, 1), (1, 0)):
                if i + di < n and j + dj < n:
                    a, b = nid(i, j), nid(i + di, j + dj)
                    way = 1_000_000 + a * 1000 + b
                    for u, v in ((a, b), (b, a)):
                        graph.add_edge(
                            u,
                            v,
                            length=STEP_M,
                            highway="residential",
                            surface="asphalt",
                            way_id=way,
                        )
    return graph


def loop_nodes(side: int = 6) -> list[tuple[int, int]]:
    """(i, j) of a clockwise square loop of `side` edges starting at (0, 0)."""
    east = [(0, j) for j in range(side + 1)]
    north = [(i, side) for i in range(1, side + 1)]
    west = [(side, j) for j in range(side - 1, -1, -1)]
    south = [(i, 0) for i in range(side - 1, -1, -1)]
    return east + north + west + south


def to_node_ids(path: list[tuple[int, int]]) -> list[int]:
    return [nid(i, j) for i, j in path]


def _to_xy(path: list[tuple[int, int]]) -> list[tuple[float, float]]:
    return [(j * STEP_M, i * STEP_M) for i, j in path]


def walk(
    path: list[tuple[int, int]],
    speed: float = 3.0,
    stops: dict[float, float] | None = None,
    slow: tuple[float, float, float] | None = None,
    noise_m: float = 1.0,
    seed: int = 1,
) -> list[tuple[datetime, float, float]]:
    """Samples (time, lon, lat) at 1 Hz along a grid path.

    stops maps a distance along the path to the seconds spent standing there; slow is
    (from_m, to_m, speed_ms) for a slower stretch.
    """
    rng = random.Random(seed)
    xy = _to_xy(path)
    seg_len = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(xy, xy[1:], strict=False)]
    total = sum(seg_len)
    pending = sorted((stops or {}).items())
    samples: list[tuple[datetime, float, float]] = []
    dist, t = 0.0, 0
    hold = 0.0

    def position(d: float) -> tuple[float, float]:
        for (a, b), length in zip(zip(xy, xy[1:], strict=False), seg_len, strict=True):
            if d <= length or (a, b) == (xy[-2], xy[-1]):
                f = min(1.0, d / length)
                return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
            d -= length
        return xy[-1]

    while True:
        px, py = position(dist)
        x, y = px + rng.gauss(0, noise_m), py + rng.gauss(0, noise_m)
        samples.append((RUN_START + timedelta(seconds=t), LON0 + x / KX, LAT0 + y / KY))
        t += 1
        if hold > 0:
            hold -= 1
            continue
        if pending and dist >= pending[0][0]:
            hold = pending.pop(0)[1] - 1
            continue
        if dist >= total:
            break
        v = speed
        if slow is not None and slow[0] <= dist < slow[1]:
            v = slow[2]
        dist = min(total, dist + v)
    return samples


def gpx_bytes(samples: list[tuple[datetime, float, float]], hdop: float | None = None) -> bytes:
    pts = "".join(
        f'<trkpt lat="{lat:.7f}" lon="{lon:.7f}"><time>{t.strftime("%Y-%m-%dT%H:%M:%SZ")}</time>'
        + (f"<hdop>{hdop}</hdop>" if hdop is not None else "")
        + "</trkpt>"
        for t, lon, lat in samples
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">'
        f"<trk><trkseg>{pts}</trkseg></trk></gpx>"
    )
    return xml.encode("utf-8")


def _fit_crc(data: bytes, crc: int = 0) -> int:
    table = [0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
             0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400]  # fmt: skip
    for byte in data:
        tmp = table[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ tmp ^ table[byte & 0xF]
        tmp = table[crc & 0xF]
        crc = (crc >> 4) & 0x0FFF
        crc = crc ^ tmp ^ table[(byte >> 4) & 0xF]
    return crc


def fit_bytes(
    samples: list[tuple[datetime, float, float]], accuracy: list[int] | None = None
) -> bytes:
    """A minimal FIT file: one definition and one record message per sample."""
    fields = [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85)]
    if accuracy is not None:
        fields.append((31, 1, 0x02))  # gps_accuracy (metres, uint8)
    definition = bytes([0x40, 0, 0]) + struct.pack("<HB", 20, len(fields))
    for num, size, base in fields:
        definition += bytes([num, size, base])
    body = definition
    for k, (t, lon, lat) in enumerate(samples):
        stamp = int((t - FIT_EPOCH).total_seconds())
        body += bytes([0x00]) + struct.pack(
            "<Ill", stamp, round(lat * 2**31 / 180.0), round(lon * 2**31 / 180.0)
        )
        if accuracy is not None:
            body += struct.pack("<B", accuracy[k])
    header = struct.pack("<BBHI4s", 14, 0x10, 2132, len(body), b".FIT")
    header += struct.pack("<H", _fit_crc(header))
    return header + body + struct.pack("<H", _fit_crc(header + body))
