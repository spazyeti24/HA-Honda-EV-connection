"""Number entities: climate temperature, update interval, charge target."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberMode,
    RestoreNumber,
    NumberEntity,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import PrologueConfigEntry
from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_CLIMATE_TEMP_F,
    MAX_CLIMATE_TEMP_F,
    MAX_SCAN_INTERVAL,
    MIN_CLIMATE_TEMP_F,
    MIN_SCAN_INTERVAL,
)
from .coordinator import PrologueCoordinator
from .entity import PrologueControlEntity, PrologueEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PrologueConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            PrologueClimateTemperature(coordinator),
            PrologueUpdateInterval(coordinator),
            PrologueChargeTarget(coordinator),
        ]
    )


class PrologueClimateTemperature(PrologueControlEntity, RestoreNumber):
    """Temperature used by the Start climate button (kept in Home Assistant)."""

    _attr_name = "Climate temperature"
    _attr_icon = "mdi:thermometer"
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.FAHRENHEIT
    _attr_native_min_value = MIN_CLIMATE_TEMP_F
    _attr_native_max_value = MAX_CLIMATE_TEMP_F
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: PrologueCoordinator) -> None:
        super().__init__(coordinator, "climate_temperature")
        self._attr_native_value = DEFAULT_CLIMATE_TEMP_F

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            self._attr_native_value = last.native_value
        self.coordinator.climate_temperature = self._attr_native_value

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = value
        self.coordinator.climate_temperature = value
        self.async_write_ha_state()


class PrologueUpdateInterval(PrologueControlEntity, NumberEntity):
    """How often Home Assistant checks the car. 0 = only when you press Refresh."""

    _attr_name = "Update interval"
    _attr_icon = "mdi:timer-sync-outline"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = MIN_SCAN_INTERVAL
    _attr_native_max_value = MAX_SCAN_INTERVAL
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: PrologueCoordinator) -> None:
        super().__init__(coordinator, "update_interval")

    @property
    def native_value(self) -> float:
        return self.coordinator.scan_interval_minutes

    async def async_set_native_value(self, value: float) -> None:
        entry = self.coordinator.config_entry
        # Saving the option triggers the update listener, which re-arms the timer.
        self.hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_SCAN_INTERVAL: int(value)}
        )
        self.async_write_ha_state()


class PrologueChargeTarget(PrologueEntity, NumberEntity):
    """The car's target charge level (written to the car)."""

    _attr_name = "Charge target level"
    _attr_icon = "mdi:battery-charging-80"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 40
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_mode = NumberMode.SLIDER
    # Off by default until confirmed working on your car.
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: PrologueCoordinator) -> None:
        super().__init__(coordinator, "charge_target_level")

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.target_charge_level

    async def async_set_native_value(self, value: float) -> None:
        coordinator = self.coordinator
        await coordinator.async_run_command(
            "Set charge target",
            lambda: coordinator.api.set_charge_target(coordinator.vin, int(value)),
        )
