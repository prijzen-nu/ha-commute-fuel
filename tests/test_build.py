"""Tests for making the road file from OpenStreetMap data."""

from pathlib import Path

import pytest

from custom_components.prijzen_commute_fuel.network import RoadNetwork

from .conftest import HOME, WORK

pytest.importorskip("osmium")

from tools.build_network import add_stations, build

# A main road (1-5) with a bend (2), a station yard (10-12) between 3 and the pump,
# a private road that would be shorter, and a loose main road nobody can reach.
OSM = """<osm version="0.6">
{nodes}
<node id="50" lat="52.0041" lon="5.0201"><tag k="amenity" v="fuel"/><tag k="brand" v="TinQ"/></node>
<way id="1"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/><nd ref="5"/><tag k="highway" v="secondary"/><tag k="maxspeed" v="80"/></way>
<way id="2"><nd ref="3"/><nd ref="10"/><nd ref="11"/><tag k="highway" v="service"/></way>
<way id="3"><nd ref="4"/><nd ref="11"/><tag k="highway" v="service"/><tag k="access" v="private"/></way>
<way id="4"><nd ref="20"/><nd ref="21"/><tag k="highway" v="primary"/></way>
<way id="5"><nd ref="4"/><nd ref="30"/><tag k="highway" v="service"/><tag k="oneway" v="-1"/></way>
<way id="6"><nd ref="30"/><nd ref="31"/><tag k="route" v="ferry"/><tag k="motor_vehicle" v="yes"/></way>
<way id="7"><nd ref="31"/><nd ref="32"/><tag k="highway" v="primary"/></way>
</osm>"""
NODES = {
    1: (52.0, 5.0),
    2: (52.0, 5.002),
    3: (52.0, 5.02),
    4: (52.0, 5.03),
    5: (52.0, 5.06),
    10: (52.002, 5.02),
    11: (52.004, 5.02),
    20: (52.1, 5.0),
    30: (51.999, 5.03),
    31: (51.99, 5.03),
    32: (51.98, 5.03),
    21: (52.1, 5.01),
}


def test_build(tmp_path: Path) -> None:
    """The station is reached over its own yard, and the loose road is gone."""
    source = tmp_path / "map.osm"
    source.write_text(
        OSM.format(
            nodes="\n".join(
                f'<node id="{i}" lat="{lat}" lon="{lon}"/>'
                for i, (lat, lon) in sorted(NODES.items())
            )
        )
    )
    stations = {
        "url": {"brands": ["tinq"], "words": ["utrecht"], "place": [52.0035, 5.021]}
    }
    network = build(source, stations, "test")
    assert (network.stations["url"]["lat"], network.stations["url"]["lon"]) == (
        52.0041,
        5.0201,
    )
    assert max(network.lats) < 5_201_000
    # Over the water, with a quay that is mapped in one direction only.
    _, metres, seconds = network.commute(NODES[1], NODES[32], True)
    assert metres == pytest.approx(4310, abs=20)
    assert seconds > 600
    detours, metres, _ = network.commute(NODES[1], NODES[5], True)
    assert metres == pytest.approx(4110, abs=20)
    # 445 m in and 445 m out.
    assert detours["url"].metres == pytest.approx(890, abs=5)


def test_add_by_postcode(network: RoadNetwork) -> None:
    """A new station goes on the nearest road, and one along a motorway waits."""
    network.snappable[3] = 0
    place = [network.lats[2] / 1e5 + 0.002, network.lons[2] / 1e5]
    motorway = [network.lats[3] / 1e5 + 0.001, network.lons[3] / 1e5]
    known = dict(network.stations)
    del network.stations[next(k for k, v in known.items() if v["node"] == 2)]
    add_stations(
        network,
        {
            "new": {"place": place, "rough": False},
            "motorway": {"place": motorway, "rough": False},
            "rough": {"place": place, "rough": True},
        },
    )
    assert "motorway" not in network.stations
    assert "rough" not in network.stations
    detours, _, _ = network.commute(HOME, WORK, True)
    # 223 m from the road, there and back.
    assert detours["new"].metres == pytest.approx(2 * 223 * 1.3, abs=4)
