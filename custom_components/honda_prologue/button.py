"""Buttons for Honda Prologue: refresh and remote commands."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import PrologueConfigEntry
from .const import DEFAULT_CLIMATE_TEMP_F
from .coordinator import PrologueCoordinator
from .entity import PrologueControlEntity


@dataclass(frozen=True, kw_only=True)
class PrologueButtonDescription(ButtonEntityDescription):
    press_fn: Callable[[PrologueCoordinator], Awaitable[None]]


async def _start_climate(c: PrologueCoordinator) -> None:
    temp = int(c.climate_temperature or DEFAULT_CLIMATE_TEMP_F)
    await c.async_run_command(
        "Start climate", lambda: c.api.start_climate(c.vin, c.pin, temp)
    )


BUTTONS: tuple[PrologueButtonDescription, ...] = (
    PrologueButtonDescription(
        key="start_climate",
        name="Start climate",
        icon="mdi:fan",
        press_fn=_start_climate,
    ),
    PrologueButtonDescription(
        key="stop_climate",
        name="Stop climate",
        icon="mdi:fan-off",
        press_fn=lambda c: c.async_run_command(
            "Stop climate", lambda: c.api.stop_climate(c.vin, c.pin)
        ),
    ),
    PrologueButtonDescription(
        key="lock",
        name="Lock doors",
        icon="mdi:car-door-lock",
        press_fn=lambda c: c.async_run_command(
            "Lock", lambda: c.api.lock(c.vin, c.pin)
        ),
    ),
    PrologueButtonDescription(
        key="unlock",
        name="Unlock doors",
        icon="mdi:car-door-lock-open",
        press_fn=lambda c: c.async_run_command(
            "Unlock", lambda: c.api.unlock(c.vin, c.pin)
        ),
    ),
    PrologueButtonDescription(
        key="flash_lights",
        name="Flash lights",
        icon="mdi:car-light-high",
        press_fn=lambda c: c.async_run_command(
            "Flash lights", lambda: c.api.flash_lights(c.vin, c.pin)
        ),
    ),
    PrologueButtonDescription(
        key="sound_horn",
        name="Sound horn",
        icon="mdi:bullhorn",
        # Off by default so it can't be pressed by accident.
        entity_registry_enabled_default=False,
        press_fn=lambda c: c.async_run_command(
            "Sound horn", lambda: c.api.sound_horn(c.vin, c.pin)
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PrologueConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[ButtonEntity] = [PrologueRefreshButton(coordinator)]
    entities.extend(PrologueButton(coordinator, d) for d in BUTTONS)
    async_add_entities(entities)


class PrologueRefreshButton(PrologueControlEntity, ButtonEntity):
    """Ask the car for fresh data right now."""

    _attr_name = "Refresh"
    _attr_icon = "mdi:refresh"

    def __init__(self, coordinator: PrologueCoordinator) -> None:
        super().__init__(coordinator, "refresh")

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()


class PrologueButton(PrologueControlEntity, ButtonEntity):
    entity_description: PrologueButtonDescription

    def __init__(self, coordinator, description: PrologueButtonDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        await self.entity_description.press_fn(self.coordinator)
