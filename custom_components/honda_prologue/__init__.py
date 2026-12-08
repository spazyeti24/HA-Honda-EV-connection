"""Honda Prologue integration for Home Assistant.

Based on the Logue app by mcspencehouse
(https://github.com/mcspencehouse/logue-app, MIT License).
"""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import HondaApi
from .const import (
    ATTR_TEMPERATURE,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_CLIMATE_TEMP_F,
    MIN_CLIMATE_TEMP_F,
    SERVICE_START_CLIMATE,
)
from .coordinator import PrologueCoordinator

_LOGGER = logging.getLogger(__name__)

CARD_URL = "/honda_prologue"
CARD_VERSION = "0.2.0"

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SENSOR,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type PrologueConfigEntry = ConfigEntry[PrologueCoordinator]

START_CLIMATE_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): cv.string,
        vol.Optional(ATTR_TEMPERATURE): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_CLIMATE_TEMP_F, max=MAX_CLIMATE_TEMP_F)
        ),
    }
)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the start_climate action."""

    async def _start_climate(call: ServiceCall) -> None:
        device = dr.async_get(hass).async_get(call.data["device_id"])
        coordinator: PrologueCoordinator | None = None
        if device:
            for entry_id in device.config_entries:
                entry = hass.config_entries.async_get_entry(entry_id)
                if entry and entry.domain == DOMAIN and getattr(entry, "runtime_data", None):
                    coordinator = entry.runtime_data
                    break
        if coordinator is None:
            raise ServiceValidationError("That device is not a Honda Prologue")
        temperature = int(
            call.data.get(ATTR_TEMPERATURE)
            or coordinator.climate_temperature
            or 72
        )
        await coordinator.async_run_command(
            "Start climate",
            lambda: coordinator.api.start_climate(
                coordinator.vin, coordinator.pin, temperature
            ),
        )

    hass.services.async_register(
        DOMAIN, SERVICE_START_CLIMATE, _start_climate, schema=START_CLIMATE_SCHEMA
    )
    await _async_register_card(hass)
    return True


async def _async_register_card(hass: HomeAssistant) -> None:
    """Serve the dashboard card and load it in the frontend automatically."""
    if getattr(hass, "http", None) is None or "frontend" not in hass.config.components:
        return
    try:
        from homeassistant.components.frontend import add_extra_js_url
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    CARD_URL, str(Path(__file__).parent / "frontend"), False
                )
            ]
        )
        add_extra_js_url(hass, f"{CARD_URL}/honda-prologue-card.js?v={CARD_VERSION}")
    except Exception:  # noqa: BLE001 - the card is optional; never block setup
        _LOGGER.warning("Could not register the Honda Prologue dashboard card", exc_info=True)


async def async_setup_entry(hass: HomeAssistant, entry: PrologueConfigEntry) -> bool:
    """Set up the car from a config entry."""
    api = HondaApi(
        async_get_clientsession(hass),
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
    )
    coordinator = PrologueCoordinator(hass, entry, api)
    # First check at startup. If the car doesn't answer, entities start
    # empty and fill in on the next scheduled check or a manual refresh.
    await coordinator.async_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: PrologueConfigEntry) -> None:
    """Apply a new update interval without reloading."""
    coordinator = entry.runtime_data
    coordinator.apply_scan_interval(
        entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    )


async def async_unload_entry(hass: HomeAssistant, entry: PrologueConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
