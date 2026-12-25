"""Sensors for a commute."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import CURRENCY_EURO, EntityStateAttribute, UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .advice import Advice, Option
from .const import ATTRIBUTION, DOMAIN, SITE_URL
from .coordinator import CommuteConfigEntry, CommuteCoordinator

PARALLEL_UPDATES = 0
SHOWN_OPTIONS = 5


def _option(option: Option) -> dict[str, Any]:
    station = option.station
    return {
        "station": station.name,
        "place": station.place,
        "price": station.price,
        "price_date": station.date.isoformat() if station.date else None,
        "detour_km": round(option.detour.metres / 1000, 1),
        "detour_minutes": round(option.detour.seconds / 60),
        "direction": "to_home" if option.detour.returning else "to_work",
        "total_cost": round(option.cost, 2),
        "url": station.station_id,
    }


@dataclass(frozen=True, kw_only=True)
class CommuteSensorDescription(SensorEntityDescription):
    """Describes a commute sensor."""

    value: Callable[[Advice], str | float | None]


def _best[T](value: Callable[[Option], T]) -> Callable[[Advice], T | None]:
    return lambda advice: value(advice.best) if advice.best else None


SENSORS = (
    CommuteSensorDescription(
        key="best_station",
        translation_key="best_station",
        value=_best(lambda option: option.station.name),
    ),
    CommuteSensorDescription(
        key="price",
        translation_key="price",
        native_unit_of_measurement=f"{CURRENCY_EURO}/L",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value=_best(lambda option: option.station.price),
    ),
    CommuteSensorDescription(
        key="detour",
        translation_key="detour",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=1,
        value=_best(lambda option: round(option.detour.metres / 1000, 1)),
    ),
    CommuteSensorDescription(
        key="detour_saving",
        translation_key="detour_saving",
        native_unit_of_measurement=CURRENCY_EURO,
        suggested_display_precision=2,
        value=lambda advice: advice.saving_detour,
    ),
    CommuteSensorDescription(
        key="average_saving",
        translation_key="average_saving",
        native_unit_of_measurement=CURRENCY_EURO,
        suggested_display_precision=2,
        value=lambda advice: advice.saving_average,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CommuteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(
        CommuteSensor(entry.runtime_data, description) for description in SENSORS
    )


class CommuteSensor(CoordinatorEntity[CommuteCoordinator], SensorEntity):
    """A sensor of a commute."""

    entity_description: CommuteSensorDescription
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION
    _unrecorded_attributes = frozenset({"alternatives", "url"})

    def __init__(
        self, coordinator: CommuteCoordinator, description: CommuteSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Prijzen.nu",
            configuration_url=SITE_URL,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    @override
    def native_value(self) -> str | float | None:
        """Return the value."""
        value = self.entity_description.value(self.coordinator.data)
        return round(value, 3) if isinstance(value, float) else value

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the station's details and the runners-up."""
        best = self.coordinator.data.best
        usual = self.coordinator.data.usual
        if self.entity_description.key == "detour_saving" and usual:
            return {
                "compared_with": usual.station.name,
                "compared_with_detour_km": round(usual.detour.metres / 1000, 1),
            }
        if self.entity_description.key != "best_station" or best is None:
            return None
        attributes = _option(best)
        # With these the station shows on a map card.
        attributes[EntityStateAttribute.LATITUDE] = best.detour.latitude
        attributes[EntityStateAttribute.LONGITUDE] = best.detour.longitude
        attributes["alternatives"] = [
            _option(option) for option in self.coordinator.data.options[1:SHOWN_OPTIONS]
        ]
        return attributes
