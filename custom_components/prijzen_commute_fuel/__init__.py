"""The cheapest fuel station on your commute, with prices from Prijzen.nu."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import CommuteConfigEntry, CommuteCoordinator, route_store

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: CommuteConfigEntry) -> bool:
    """Set up a commute."""
    coordinator = CommuteCoordinator(hass, entry)
    entry.async_on_unload(coordinator.clear_issue)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: CommuteConfigEntry) -> bool:
    """Unload a commute."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: CommuteConfigEntry) -> None:
    """Delete the stored detours with the commute."""
    await route_store(hass, entry.entry_id).async_remove()
