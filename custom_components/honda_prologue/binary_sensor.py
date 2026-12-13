"""Binary sensors for Honda Prologue."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import PrologueConfigEntry
from .const import CLIMATE_OFF_STATES
from .coordinator import VehicleData
from .entity import PrologueEntity


@dataclass(frozen=True, kw_only=True)
class PrologueBinaryDescription(BinarySensorEntityDescription):
    value_fn: Callable[[VehicleData], bool | None]
    attrs_fn: Callable[[VehicleData], dict[str, Any]] | None = None


def _climate_reported_attrs(d: VehicleData) -> dict[str, Any]:
    """Honda's own climate report, which can stay on after a session ends."""
    reported = d.climate_reported
    return {
        "reported_status": reported,
        "reported_on": None if reported is None else reported not in CLIMATE_OFF_STATES,
    }


BINARY_SENSORS: tuple[PrologueBinaryDescription, ...] = (
    PrologueBinaryDescription(
        key="plugged_in",
        name="Plugged in",
        device_class=BinarySensorDeviceClass.PLUG,
        value_fn=lambda d: d.plugged_in,
    ),
    PrologueBinaryDescription(
        key="charging",
        name="Charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
        value_fn=lambda d: d.charging,
    ),
    PrologueBinaryDescription(
        key="climate_on",
        name="Climate running",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda d: (
            None if d.climate_status is None else d.climate_status not in CLIMATE_OFF_STATES
        ),
        attrs_fn=_climate_reported_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PrologueConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        PrologueBinarySensor(coordinator, description) for description in BINARY_SENSORS
    )


class PrologueBinarySensor(PrologueEntity, BinarySensorEntity):
    entity_description: PrologueBinaryDescription

    def __init__(self, coordinator, description: PrologueBinaryDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data)
