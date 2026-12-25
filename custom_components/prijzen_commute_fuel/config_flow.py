"""Config flow: home and work on the map, then the car."""

from typing import Any, override

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    LocationSelector,
    LocationSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)
import probatio

from .address import AddressError, async_find_address
from .const import (
    CONF_CONSUMPTION,
    CONF_FUEL,
    CONF_HOME,
    CONF_HOME_ADDRESS,
    CONF_LITRES,
    CONF_MAX_DETOUR,
    CONF_MAX_MINUTES,
    CONF_MIN_SAVING,
    CONF_RETURN_TRIP,
    CONF_WORK,
    CONF_WORK_ADDRESS,
    DEFAULT_CONSUMPTION,
    DEFAULT_LITRES,
    DEFAULT_MAX_DETOUR,
    DEFAULT_MAX_MINUTES,
    DEFAULT_MIN_SAVING,
    DOMAIN,
    FUELS,
    ROADS_FILE,
)
from .coordinator import CommuteConfigEntry, point
from .network import NoRouteError, OutsideNetworkError, RoadNetwork, distance

ROUTE_SCHEMA = {
    probatio.Required(CONF_HOME): LocationSelector(
        LocationSelectorConfig(icon="mdi:home")
    ),
    probatio.Optional(CONF_HOME_ADDRESS): TextSelector(),
    probatio.Required(CONF_WORK): LocationSelector(
        LocationSelectorConfig(icon="mdi:briefcase")
    ),
    probatio.Optional(CONF_WORK_ADDRESS): TextSelector(),
    probatio.Required(CONF_RETURN_TRIP, default=True): BooleanSelector(),
}


def _number(low: float, high: float, step: float, unit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(min=low, max=high, step=step, unit_of_measurement=unit)
    )


CAR_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_FUEL, default=FUELS[0]): SelectSelector(
            SelectSelectorConfig(options=FUELS, translation_key=CONF_FUEL)
        ),
        probatio.Required(CONF_MAX_DETOUR, default=DEFAULT_MAX_DETOUR): _number(
            0.5, 20, 0.5, "km"
        ),
        probatio.Required(CONF_MAX_MINUTES, default=DEFAULT_MAX_MINUTES): _number(
            1, 60, 1, "min"
        ),
        probatio.Required(CONF_MIN_SAVING, default=DEFAULT_MIN_SAVING): _number(
            0, 25, 0.5, "€"
        ),
        probatio.Required(CONF_LITRES, default=DEFAULT_LITRES): _number(5, 120, 1, "L"),
        probatio.Required(CONF_CONSUMPTION, default=DEFAULT_CONSUMPTION): _number(
            2, 25, 0.1, "L/100 km"
        ),
    }
)


def _check_route(home: tuple[float, float], work: tuple[float, float]) -> str | None:
    """Return what is wrong with a route, if anything (runs in the executor)."""
    if distance(*home, *work) < 500:
        return "too_close"
    try:
        RoadNetwork.load(ROADS_FILE).commute(home, work, False)
    except OutsideNetworkError, NoRouteError:
        return "no_route"
    return None


class CommuteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}
        self._title = ""

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: CommuteConfigEntry) -> CommuteOptionsFlow:
        """Return the options flow."""
        return CommuteOptionsFlow()

    async def _route_errors(self, user_input: dict[str, Any]) -> dict[str, str]:
        """Move the pins to the typed addresses, and check the route."""
        errors: dict[str, str] = {}
        for place, field in (
            (CONF_HOME, CONF_HOME_ADDRESS),
            (CONF_WORK, CONF_WORK_ADDRESS),
        ):
            if not (address := user_input.get(field, "").strip()):
                user_input.pop(field, None)
                continue
            try:
                found = await async_find_address(
                    async_get_clientsession(self.hass), address
                )
            except AddressError:
                errors[field] = "address_unavailable"
                continue
            if found is None:
                errors[field] = "address_not_found"
                continue
            # From here on the pin holds the place; the address itself isn't kept.
            user_input[place] = {CONF_LATITUDE: found[0], CONF_LONGITUDE: found[1]}
            del user_input[field]
        if errors:
            return errors
        error = await self.hass.async_add_executor_job(
            _check_route, point(user_input[CONF_HOME]), point(user_input[CONF_WORK])
        )
        return {"base": error} if error else {}

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for home and work."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._route_errors(user_input)
            if not errors:
                self._title = user_input.pop(CONF_NAME)
                self._data = user_input
                return await self.async_step_car()
        here = {
            CONF_LATITUDE: self.hass.config.latitude,
            CONF_LONGITUDE: self.hass.config.longitude,
        }
        schema = probatio.Schema(
            {probatio.Required(CONF_NAME): TextSelector(), **ROUTE_SCHEMA}
        )
        dutch = self.hass.config.language == "nl"
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                user_input
                or {
                    CONF_NAME: "Woon-werkroute" if dutch else "Commute",
                    CONF_HOME: here,
                    CONF_WORK: here,
                },
            ),
            errors=errors,
        )

    async def async_step_car(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the fuel and how far to detour."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._title, data=self._data, options=user_input
            )
        return self.async_show_form(step_id="car", data_schema=CAR_SCHEMA)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Move home or work."""
        assert self.source == SOURCE_RECONFIGURE
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._route_errors(user_input)
            if not errors:
                return self.async_update_reload_and_abort(entry, data=user_input)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                probatio.Schema(ROUTE_SCHEMA), user_input or entry.data
            ),
            errors=errors,
        )


class CommuteOptionsFlow(OptionsFlowWithReload):
    """Change the car settings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the car settings."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                CAR_SCHEMA, self.config_entry.options
            ),
        )
