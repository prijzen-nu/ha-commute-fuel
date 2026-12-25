"""Tests for the routing."""

from pathlib import Path

import pytest

from custom_components.prijzen_commute_fuel.network import (
    NoRouteError,
    OutsideNetworkError,
    RoadNetwork,
)

from .conftest import HOME, TINQ, WORK


def test_detours(network: RoadNetwork) -> None:
    """Every station gets its smallest detour, there or back."""
    detours, metres, seconds = network.commute(HOME, WORK, True)
    assert metres == 10_000
    assert seconds == 500
    found = {k.removeprefix(TINQ): (d.metres, d.returning) for k, d in detours.items()}
    assert found == {
        "on": (0, False),
        "near": (2000, False),
        "far": (12_000, False),
        "back": (200, True),
    }


def test_one_way_station(network: RoadNetwork) -> None:
    """On the way to work the loop station means driving back."""
    detours, _, _ = network.commute(HOME, WORK, False)
    assert detours[TINQ + "back"].metres == 2500 + 200 + 2500


def test_file(network: RoadNetwork, tmp_path: Path) -> None:
    """A saved network is the same after loading, and saves to the same bytes."""
    path, again = tmp_path / "a", tmp_path / "b"
    network.save(path)
    loaded = RoadNetwork.load(path)
    assert loaded.commute(HOME, WORK, True) == network.commute(HOME, WORK, True)
    loaded.save(again)
    assert again.read_bytes() == path.read_bytes()


def test_outside(network: RoadNetwork) -> None:
    """A place far from any road is refused."""
    with pytest.raises(OutsideNetworkError):
        network.commute(HOME, (48.8, 2.3), True)


def test_no_route(network: RoadNetwork) -> None:
    """Two places without a road between them."""
    for column in network.edges:
        del column[:]
    with pytest.raises(NoRouteError):
        network.commute(HOME, WORK, True)
