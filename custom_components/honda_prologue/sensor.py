"""Sensors for Honda Prologue."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfLength,
    UnitOfPressure,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import PrologueConfigEntry
from .const import TIRE_POSITIONS
from .coordinator import VehicleData
from .entity import PrologueEntity


@dataclass(frozen=True, kw_only=True)
class PrologueSensorDescription(SensorEntityDescription):
    value_fn: Callable[[VehicleData], Any]


SENSORS: tuple[PrologueSensorDescription, ...] = (
    PrologueSensorDescription(
        key="battery_level",
        name="Battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.battery_level,
    ),
    PrologueSensorDescription(
        key="range",
        name="Range",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.MILES,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda d: d.range_miles,
    ),
    PrologueSensorDescription(
        key="charge_status",
        name="Charging status",
        icon="mdi:ev-station",
        value_fn=lambda d: d.charge_status.capitalize() if d.charge_status else None,
    ),
    PrologueSensorDescription(
        key="target_charge_level",
        name="Charge target",
        native_unit_of_measurement=PERCENTAGE,
        icon="mdi:battery-charging-80",
        value_fn=lambda d: d.target_charge_level,
    ),
    PrologueSensorDescription(
        key="charge_complete",
        name="Charge complete",
        icon="mdi:clock-end",
        value_fn=lambda d: d.charge_complete,
    ),
    PrologueSensorDescription(
        key="charge_voltage",
        name="Charging voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.charge_voltage,
    ),
    PrologueSensorDescription(
        key="charge_current",
        name="Charging current",
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda d: d.charge_current,
    ),
    PrologueSensorDescription(
        key="climate_status",
        name="Climate",
        icon="mdi:fan",
        value_fn=lambda d: d.climate_status.capitalize() if d.climate_status else None,
    ),
    PrologueSensorDescription(
        key="last_updated",
        name="Last updated",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.last_updated,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PrologueConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        PrologueSensor(coordinator, description) for description in SENSORS
    ]
    entities.append(PrologueOdometer(coordinator))
    entities.extend(
        PrologueTireSensor(coordinator, pos, name) for pos, name in TIRE_POSITIONS.items()
    )
    async_add_entities(entities)


class PrologueSensor(PrologueEntity, SensorEntity):
    entity_description: PrologueSensorDescription

    def __init__(self, coordinator, description: PrologueSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)


class PrologueOdometer(PrologueEntity, SensorEntity):
    _attr_name = "Odometer"
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "odometer")

    @property
    def native_unit_of_measurement(self) -> str:
        data = self.coordinator.data
        if data is not None and data.odometer_unit == "km":
            return UnitOfLength.KILOMETERS
        return UnitOfLength.MILES

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.odometer


class PrologueTireSensor(PrologueEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.PRESSURE
    _attr_native_unit_of_measurement = UnitOfPressure.KPA
    _attr_suggested_unit_of_measurement = UnitOfPressure.PSI
    _attr_suggested_display_precision = 1
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, position: str, name: str) -> None:
        super().__init__(coordinator, f"tire_{position}")
        self._position = position
        self._attr_name = name

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.tire_pressure_kpa.get(self._position)
