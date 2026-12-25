"""Tests for the ranking and the prices."""

from dataclasses import replace
from datetime import date

import pytest

from custom_components.prijzen_commute_fuel.advice import Advice, advise
from custom_components.prijzen_commute_fuel.feed import FeedError, parse
from custom_components.prijzen_commute_fuel.network import RoadNetwork

from .conftest import HOME, TINQ, WORK, item

TODAY = date(2026, 12, 25)


def _advise(network: RoadNetwork, payload: dict, km: float, litres: float) -> Advice:
    prices = parse(payload, TODAY)
    detours, _, _ = network.commute(HOME, WORK, True)
    return advise(
        prices.stations["euro95"],
        detours,
        prices.national_average["euro95"],
        km,
        litres,
        6.5,
    )


def test_detour_pays_off(network: RoadNetwork, payload: dict) -> None:
    """Two extra kilometres for five cents less, on 40 litres."""
    advice = _advise(network, payload, 5, 40)
    assert advice.best
    assert advice.best.station.station_id == TINQ + "near"
    assert [o.station.name for o in advice.options] == [
        "Tinq near",
        "Tinq back",
        "Tinq on",
    ]
    burnt = 2 * 0.065 * 2.00
    # "back" is 200 m extra, which counts as on the route.
    assert advice.saving_detour == pytest.approx(40 * 0.05 - burnt + 0.2 * 0.065 * 2.05)
    assert advice.saving_average == pytest.approx(40 * 0.20 - burnt)


def test_detour_not_worth_it(network: RoadNetwork, payload: dict) -> None:
    """With a few litres the lowest price isn't the cheapest stop."""
    advice = _advise(network, payload, 5, 2)
    assert advice.best
    assert advice.best.station.station_id == TINQ + "back"
    assert advice.saving_detour == 0


def test_cent_is_no_reason_to_detour(network: RoadNetwork, payload: dict) -> None:
    """Prices move by a cent a day, so a cent less doesn't make a detour the best."""
    payload["items"][0]["perLitre"] = 2.009
    advice = _advise(network, payload, 5, 100)
    assert advice.best
    assert advice.best.station.station_id == TINQ + "on"
    assert advice.saving_detour == 0


def test_max_detour(network: RoadNetwork, payload: dict) -> None:
    """Stations past the limit stay out."""
    names = {o.station.name for o in _advise(network, payload, 1, 40).options}
    assert names == {"Tinq on", "Tinq back"}
    assert len(_advise(network, payload, 12, 40).options) == 4


def test_slow_way_is_a_detour(network: RoadNetwork, payload: dict) -> None:
    """A station that is no kilometres but many minutes extra isn't on the route."""
    prices = parse(payload, TODAY).stations["euro95"]
    detours, _, _ = network.commute(HOME, WORK, True)
    for seconds, count, on_route in ((60, 1, True), (300, 1, False), (1150, 0, None)):
        slow = {TINQ + "on": replace(detours[TINQ + "on"], seconds=seconds)}
        options = advise(prices, slow, None, 5, 40, 6.5).options
        assert len(options) == count
        assert all(option.on_route is on_route for option in options)


def test_nothing_on_the_route(network: RoadNetwork, payload: dict) -> None:
    """Without a station on the route, the smallest detour is what it saves against."""
    payload["items"] = [
        i for i in payload["items"] if i.get("url") not in (TINQ + "on", TINQ + "back")
    ]
    advice = _advise(network, payload, 5, 40)
    assert advice.best
    assert advice.usual is advice.best
    assert advice.saving_detour == 0
    payload["items"][0]["perLitre"] = 2.5
    advice = _advise(network, payload, 12, 40)
    assert advice.best
    assert advice.usual
    assert advice.usual.station.name == "Tinq near"
    assert advice.best is not advice.usual
    assert advice.saving_detour == pytest.approx(advice.usual.cost - advice.best.cost)


def test_nothing_in_reach(network: RoadNetwork, payload: dict) -> None:
    """No stations is an answer too, and the closest one is known."""
    advice = advise({}, {}, 2.0, 5, 40, 6)
    assert advice.best is None
    assert advice.nearest is None
    payload["items"] = [
        i
        for i in payload["items"]
        if i["kind"] != "pompprijs" or i["url"] == TINQ + "near"
    ]
    advice = _advise(network, payload, 1, 40)
    assert advice.best is None
    assert advice.nearest
    assert advice.nearest[0].name == "Tinq near"


def test_parse_skips(payload: dict) -> None:
    """Old prices, other chains, other countries and nonsense are left out."""
    payload["items"] += [
        item("old", 1.5, date="2026-08-25"),
        item("other", 1.5, providerId="shell"),
        item("abroad", 1.5, country="BE"),
        item("free", 0.0),
        {"kind": "pompprijs"},
        None,
    ]
    assert len(parse(payload, TODAY).stations["euro95"]) == 4


def test_names(payload: dict) -> None:
    """De Haan's stations keep the brand on the sign."""
    payload["items"] = [
        item("BP Barendrecht", 2.0, providerId="haan", provider="De Haan"),
        item("Akkrum", 2.0, providerId="argos", provider="Argos"),
    ]
    payload["items"] += [
        item(name, 2.0, providerId="fuelup", provider="Fuel Up", postcode=code)
        | {"url": "https://www.fuelup.nl/"}
        for name, code in (("Beverwijk", "1941 AA"), ("Haarlem", "2011 AA"))
    ]
    names = {s.name for s in parse(payload, TODAY).stations["euro95"].values()}
    assert names == {
        "BP Barendrecht",
        "Argos Akkrum",
        "Fuel Up Beverwijk",
        "Fuel Up Haarlem",
    }


@pytest.mark.parametrize("answer", [None, [], {}, {"items": [], "sources": []}])
def test_parse_errors(answer: object) -> None:
    """An answer without prices is an error, not an empty list."""
    with pytest.raises(FeedError):
        parse(answer, TODAY)
