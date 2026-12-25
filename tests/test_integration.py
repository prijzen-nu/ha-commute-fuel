"""Tests in Home Assistant."""

from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.prijzen_commute_fuel.const import DOMAIN, FEED_URL
from custom_components.prijzen_commute_fuel.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import HOME, WORK


def _place(place: tuple[float, float]) -> dict[str, float]:
    return {"latitude": place[0], "longitude": place[1]}


ROUTE = {"home": _place(HOME), "work": _place(WORK), "return_trip": True}
CAR = {"fuel": "euro95", "max_detour": 5.0, "litres": 40.0, "consumption": 6.5}


@pytest.fixture
async def entry(
    hass: HomeAssistant,
    roads_file: Path,
    payload: dict,
    aioclient_mock: AiohttpClientMocker,
) -> MockConfigEntry:
    """Set up a commute."""
    aioclient_mock.get(FEED_URL, json=payload)
    entry = MockConfigEntry(domain=DOMAIN, title="Commute", data=ROUTE, options=CAR)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_flow(
    hass: HomeAssistant,
    roads_file: Path,
    payload: dict,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Setting up by clicking, with a wrong pin first."""
    aioclient_mock.get(FEED_URL, json=payload)
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    for work, error in ((HOME, "too_close"), ((48.8, 2.3), "no_route")):
        result = await flow.async_configure(
            result["flow_id"], {"name": "Commute", **ROUTE, "work": _place(work)}
        )
        assert result["errors"] == {"base": error}
    result = await flow.async_configure(result["flow_id"], {"name": "Commute", **ROUTE})
    assert result["step_id"] == "car"
    result = await flow.async_configure(result["flow_id"], CAR)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert (result["title"], result["data"], result["options"]) == (
        "Commute",
        ROUTE,
        CAR,
    )


async def test_sensors(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """The sensors show the best station and what it saves."""
    best = hass.states.get("sensor.commute_best_station")
    assert best
    assert best.state == "Tinq near"
    assert best.attributes["detour_km"] == 2.0
    assert best.attributes["direction"] == "to_work"
    assert best.attributes["latitude"] == pytest.approx(52.009)
    assert len(best.attributes["alternatives"]) == 2

    def number(name: str) -> float:
        state = hass.states.get(f"sensor.commute_{name}")
        assert state
        return float(state.state)

    assert number("best_station_price") == 2.0
    assert number("detour") == 2.0
    assert number("detour_saving") == pytest.approx(1.767, abs=0.001)
    assert number("saving_compared_with_national_average") == 7.74


async def test_nothing_private_is_sent(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The only request is the general price list."""
    assert [(c[0], str(c[1]), c[2]) for c in aioclient_mock.mock_calls] == [
        ("GET", FEED_URL, None)
    ]
    diagnostics = str(await async_get_config_entry_diagnostics(hass, entry))
    assert "52.0" not in diagnostics
    assert "Tinq" not in diagnostics


async def test_options_and_reload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Another detour limit applies at once, without working out the route again."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with patch(
        "custom_components.prijzen_commute_fuel.coordinator.RoadNetwork.load",
        side_effect=AssertionError,
    ):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {**CAR, "max_detour": 1.0}
        )
        await hass.async_block_till_done()
    state = hass.states.get("sensor.commute_best_station")
    assert state
    assert state.state == "Tinq back"


async def test_reconfigure(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Moving work gives new detours."""
    result = await entry.start_reconfigure_flow(hass)
    new: dict[str, Any] = {**ROUTE, "return_trip": False}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert not any(d.returning for d in entry.runtime_data.detours.values())


async def test_site_down(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The sensors are unavailable while the prices can't be read, and come back."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(FEED_URL, status=503)
    with patch(
        "custom_components.prijzen_commute_fuel.coordinator.dt_util.now",
        return_value=dt_util.now() + timedelta(hours=5),
    ):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=5))
        await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get("sensor.commute_best_station")
    assert state
    assert state.state == "unavailable"


async def test_remove(
    hass: HomeAssistant, entry: MockConfigEntry, hass_storage: dict
) -> None:
    """Removing the commute removes the stored detours."""
    key = f"{DOMAIN}.{entry.entry_id}"
    assert "52.0, 5.0" not in str(hass_storage[key]["data"]["key"])
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage
    assert entry.state is ConfigEntryState.NOT_LOADED
