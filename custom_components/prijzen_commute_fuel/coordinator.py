"""Coordinator for one commute."""

from dataclasses import asdict
import hashlib
import json
import logging
import math
from typing import Any, override

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .advice import Advice, advise
from .const import (
    CONF_CONSUMPTION,
    CONF_FUEL,
    CONF_HOME,
    CONF_LITRES,
    CONF_MAX_DETOUR,
    CONF_MAX_MINUTES,
    CONF_MIN_SAVING,
    CONF_RETURN_TRIP,
    CONF_WORK,
    DEFAULT_MAX_MINUTES,
    DEFAULT_MIN_SAVING,
    DOMAIN,
    FUEL_NAMES,
    ROADS_FILE,
    UPDATE_INTERVAL,
)
from .feed import FeedError, PriceFeed
from .network import Detour, NoRouteError, OutsideNetworkError, RoadNetwork

_LOGGER = logging.getLogger(__name__)
_FEED: HassKey[PriceFeed] = HassKey(f"{DOMAIN}_feed")

type CommuteConfigEntry = ConfigEntry[CommuteCoordinator]


def point(location: dict[str, float]) -> tuple[float, float]:
    """Return a location selector's value as (latitude, longitude)."""
    return location[CONF_LATITUDE], location[CONF_LONGITUDE]


def route_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return where a commute's detours are kept."""
    return Store(hass, 1, f"{DOMAIN}.{entry_id}", private=True)


def _file_version() -> str:
    """Return a value that changes with the road data."""
    return hashlib.sha256(ROADS_FILE.read_bytes()).hexdigest()


class CommuteCoordinator(DataUpdateCoordinator[Advice]):
    """Works out the detours once, and the prices every few hours."""

    config_entry: CommuteConfigEntry

    def __init__(self, hass: HomeAssistant, entry: CommuteConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=UPDATE_INTERVAL,
        )
        self.settings: dict[str, Any] = {**entry.data, **entry.options}
        self.detours: dict[str, Detour] = {}
        self.trip_metres = 0
        self.trip_seconds = 0
        if _FEED not in hass.data:
            hass.data[_FEED] = PriceFeed(async_get_clientsession(hass))
        self._feed = hass.data[_FEED]

    @override
    async def _async_setup(self) -> None:
        """Load the detours, or work them out when the commute or the roads changed."""
        home, work = point(self.settings[CONF_HOME]), point(self.settings[CONF_WORK])
        return_trip: bool = self.settings[CONF_RETURN_TRIP]
        try:
            version = await self.hass.async_add_executor_job(_file_version)
            key = hashlib.sha256(
                json.dumps([home, work, return_trip, version]).encode()
            ).hexdigest()
            store = route_store(self.hass, self.config_entry.entry_id)
            stored = await store.async_load()
            if stored is None or stored["key"] != key:
                detours, metres, seconds = await self.hass.async_add_executor_job(
                    lambda: RoadNetwork.load(ROADS_FILE).commute(
                        home, work, return_trip
                    )
                )
                stored = {
                    "key": key,
                    "metres": metres,
                    "seconds": seconds,
                    "detours": {name: asdict(d) for name, d in detours.items()},
                }
                await store.async_save(stored)
        except (OutsideNetworkError, NoRouteError) as err:
            raise ConfigEntryError(
                translation_domain=DOMAIN, translation_key="no_route"
            ) from err
        self.trip_metres = stored["metres"]
        self.trip_seconds = stored["seconds"]
        self.detours = {name: Detour(**d) for name, d in stored["detours"].items()}

    @override
    async def _async_update_data(self) -> Advice:
        """Read the prices and rank the stations."""
        try:
            prices = await self._feed.async_get(dt_util.now())
        except FeedError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="feed_error",
                translation_placeholders={"error": str(err)},
            ) from err
        fuel = self.settings[CONF_FUEL]
        advice = advise(
            prices.stations.get(fuel, {}),
            self.detours,
            prices.national_average.get(fuel),
            max_detour_km=self.settings[CONF_MAX_DETOUR],
            # Commutes from before version 0.2 don't have these two.
            max_minutes=self.settings.get(CONF_MAX_MINUTES, DEFAULT_MAX_MINUTES),
            min_saving=self.settings.get(CONF_MIN_SAVING, DEFAULT_MIN_SAVING),
            litres=self.settings[CONF_LITRES],
            consumption=self.settings[CONF_CONSUMPTION],
        )
        self._explain(advice)
        return advice

    @property
    def _issue_id(self) -> str:
        return f"no_station_{self.config_entry.entry_id}"

    @callback
    def clear_issue(self) -> None:
        """Take the explanation away."""
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

    @callback
    def _explain(self, advice: Advice) -> None:
        """Say why the sensors are empty when no station is within the detour."""
        if advice.best:
            self.clear_issue()
            return
        placeholders = {
            "commute": self.config_entry.title,
            "fuel": FUEL_NAMES[self.settings[CONF_FUEL]],
            "max_detour": f"{self.settings[CONF_MAX_DETOUR]:g}",
        }
        if advice.nearest:
            station, detour = advice.nearest
            placeholders["station"] = station.name
            placeholders["needed"] = f"{math.ceil(detour.metres / 500) / 2:g}"
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="no_station" if advice.nearest else "no_prices",
            translation_placeholders=placeholders,
        )
