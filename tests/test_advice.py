"""Tests for the ranking and the prices."""

from dataclasses import replace
from datetime import date

import pytest

from custom_components.prijzen_commute_fuel.advice import Advice, advise
from custom_components.prijzen_commute_fuel.feed import FeedError, parse
from custom_components.prijzen_commute_fuel.network import RoadNetwork

from .conftest import HOME, TINQ, WORK, item

TODAY = date(2026, 12, 25)


def _advise(
    network: RoadNetwork,
    payload: dict,
    km: float,
    litres: float,
    minutes: float = 60,
    saving: float = 0,
) -> Advice:
    prices = parse(payload, TODAY)
    detours, _, _ = network.commute(HOME, WORK, True)
    return advise(
        prices.stations["euro95"],
        detours,
        prices.national_average["euro95"],
        max_detour_km=km,
        max_minutes=minutes,
        min_saving=saving,
        litres=litres,
        consumption=6.5,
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


def test_minimum_saving(network: RoadNetwork, payload: dict) -> None:
    """A detour that saves too little isn't advised, but stays an alternative."""
    saving = _advise(network, payload, 5, 40).saving_detour
    assert saving
    for minimum, name in ((saving, "Tinq near"), (saving + 0.01, "Tinq back")):
        advice = _advise(network, payload, 5, 40, saving=minimum)
        assert advice.best
        assert advice.best.station.name == name
        assert len(advice.options) == 3
    assert advice.saving_detour == 0


def test_maximum_time(network: RoadNetwork, payload: dict) -> None:
    """Stations that take too long are left out, unless all of them do."""
    prices = parse(payload, TODAY).stations["euro95"]
    detours, _, _ = network.commute(HOME, WORK, True)
    slow = {
        TINQ + "near": replace(detours[TINQ + "near"], seconds=301),
        TINQ + "on": replace(detours[TINQ + "on"], seconds=299),
    }

    def names(minutes: float) -> list[str]:
        advice = advise(
            prices,
            slow,
            None,
            max_detour_km=5,
            max_minutes=minutes,
            min_saving=1,
            litres=40,
            consumption=6.5,
        )
        return [option.station.name for option in advice.options]

    assert names(6) == ["Tinq near", "Tinq on"]
    assert names(5) == ["Tinq on"]
    # Then the least extra time wins, also from a lower price.
    assert names(2) == ["Tinq on", "Tinq near"]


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
    advice = advise(
        {},
        {},
        2.0,
        max_detour_km=5,
        max_minutes=5,
        min_saving=1,
        litres=40,
        consumption=6,
    )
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
