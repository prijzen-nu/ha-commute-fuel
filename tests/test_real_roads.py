"""Checks on the road data that ships with the integration."""

import pytest

from custom_components.prijzen_commute_fuel.const import ROADS_FILE
from custom_components.prijzen_commute_fuel.network import RoadNetwork

UTRECHT = (52.0894, 5.1100)
AMERSFOORT = (52.1536, 5.3730)


@pytest.fixture(scope="module")
def roads() -> RoadNetwork:
    """Return the real roads."""
    return RoadNetwork.load(ROADS_FILE)


def test_known_commute(roads: RoadNetwork) -> None:
    """Between two railway stations, with a sensible length and stations around it."""
    detours, metres, seconds = roads.commute(UTRECHT, AMERSFOORT, True)
    assert 22_000 < metres < 30_000
    assert 1_200 < seconds < 2_400
    assert sum(detour.metres < 5_000 for detour in detours.values()) >= 5


def test_islands_and_motorways(roads: RoadNetwork) -> None:
    """Texel is reached by ferry, and stations along a motorway are on the map."""
    roads.commute((53.054, 4.798), (52.638, 4.744), True)
    assert "https://tankstation.nl/tankstation/bp-bornheim/" in roads.stations
    assert len(roads.stations) > 1000
