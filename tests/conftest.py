"""A small made-up road network around Utrecht.

Home (H) and work (W) lie 10 km apart on a straight main road:

    H --- A --- B --- C --- W        (2.5 km each, two-way)

Station "on" is on B, "near" 1 km off A, "far" 6 km off C, and "back" lies on a
one-way loop that only leaves the road towards home.
"""

from array import array
from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

import pytest

from custom_components.prijzen_commute_fuel.network import RoadNetwork

LAT = 52.0
STEP = 0.0365
HOME = (LAT, 5.0)
WORK = (LAT, 5.0 + 4 * STEP)
TINQ = "https://www.tinq.nl/tankstations/"


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant find the integration."""


@pytest.fixture
def network() -> RoadNetwork:
    """Return the made-up network."""
    nodes = [(LAT, 5.0 + i * STEP) for i in range(5)]
    nodes += [(LAT + 0.009, 5.0 + STEP), (LAT + 0.054, 5.0 + 3 * STEP)]
    nodes += [(LAT - 0.001, 5.0 + 1.5 * STEP)]
    roads = []
    for i in range(4):
        roads += [(i, i + 1, 2500), (i + 1, i, 2500)]
    roads += [(1, 5, 1000), (5, 1, 1000), (3, 6, 6000), (6, 3, 6000)]
    # From B to the loop station and on to A: 200 m longer than the road itself.
    roads += [(2, 7, 1350), (7, 1, 1350)]
    edges = tuple(array("i", column) for column in zip(*roads, strict=True))
    seconds = array("i", [round(metres / 20 * 10) for metres in edges[2]])
    stations = {
        TINQ + name: {"node": node, "lat": nodes[node][0], "lon": nodes[node][1]}
        for name, node in {"on": 2, "near": 5, "far": 6, "back": 7}.items()
    }
    return RoadNetwork(
        array("i", [round(lat * 1e5) for lat, _ in nodes]),
        array("i", [round(lon * 1e5) for _, lon in nodes]),
        array("i", [1] * len(nodes)),
        (*edges, seconds),
        {"version": "test", "stations": stations},
    )


@pytest.fixture
def roads_file(network: RoadNetwork, tmp_path: Path) -> Generator[Path]:
    """Use the made-up network in the integration."""
    path = tmp_path / "roads.bin"
    network.save(path)
    base = "custom_components.prijzen_commute_fuel"
    with (
        patch(f"{base}.coordinator.ROADS_FILE", path),
        patch(f"{base}.config_flow.ROADS_FILE", path),
    ):
        yield path


def item(name: str, price: float, **extra: object) -> dict:
    """Return a price as Prijzen.nu gives it."""
    return {
        "providerId": "tinq",
        "provider": "Tinq",
        "kind": "pompprijs",
        "station": name,
        "date": None,
        "url": TINQ + name,
        "fuel": "euro95",
        "perLitre": price,
        "place": "Utrecht",
        "postcode": "3511 AB",
        **extra,
    }


@pytest.fixture
def payload() -> dict:
    """Return an answer of Prijzen.nu."""
    from homeassistant.util import dt as dt_util

    today = dt_util.now().date().isoformat()
    return {
        "sources": [{"id": "tinq", "fetchedAt": f"{today}T10:00:00Z"}],
        "items": [
            item("on", 2.10),
            item("near", 2.00),
            item("far", 1.95),
            item("back", 2.05),
            item("cbs", 2.20, kind="gemiddelde", providerId="cbs"),
        ],
    }
