"""corridor_edges must cope with edges that have different numbers of geometry points."""

from __future__ import annotations

import networkx as nx
import numpy as np
from shapely.geometry import LineString

from garmin_routes.learning.matcher import corridor_edges


def _graph() -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    nodes = {
        1: (14.4000, 50.0000),
        2: (14.4010, 50.0000),
        3: (14.4020, 50.0005),
        4: (14.5, 50.1),
        5: (14.51, 50.1),
    }
    for n, (x, y) in nodes.items():
        g.add_node(n, x=x, y=y)
    # a straight edge (2 points), a bent one (4 points) and a far-away one without geometry
    g.add_edge(1, 2, length=70.0)
    g.add_edge(
        2,
        3,
        length=90.0,
        geometry=LineString(
            [(14.4010, 50.0), (14.4013, 50.0003), (14.4017, 50.0002), (14.4020, 50.0005)]
        ),
    )
    g.add_edge(4, 5, length=700.0)
    return g


def test_edges_with_different_point_counts_are_handled() -> None:
    lon = np.array([14.4000, 14.4010, 14.4020])
    lat = np.array([50.0000, 50.0000, 50.0005])
    assert corridor_edges(_graph(), lat, lon) == {(1, 2), (2, 3)}


def test_a_trace_far_from_every_edge_finds_nothing() -> None:
    lon = np.array([15.0, 15.001])
    lat = np.array([49.0, 49.001])
    assert corridor_edges(_graph(), lat, lon) == set()


def test_a_trace_of_one_point_works() -> None:
    assert corridor_edges(_graph(), np.array([50.0]), np.array([14.4005])) == {(1, 2), (2, 3)}
