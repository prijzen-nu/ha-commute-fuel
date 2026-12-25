"""Diagnostics, without the places you live and work, or the stations near them."""

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_HOME, CONF_WORK
from .coordinator import CommuteConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: CommuteConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a commute."""
    coordinator = entry.runtime_data
    return {
        "data": async_redact_data(entry.data, {CONF_HOME, CONF_WORK}),
        "options": dict(entry.options),
        "last_update_success": coordinator.last_update_success,
        "stations_in_reach": len(coordinator.detours),
        "stations_within_detour": len(coordinator.data.options),
    }
