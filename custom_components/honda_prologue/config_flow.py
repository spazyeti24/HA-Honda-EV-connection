"""Config flow for Honda Prologue."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import HondaApi, HondaAuthError, HondaError
from .const import (
    CONF_CLIMATE_TIMEOUT,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_VIN,
    DEFAULT_CLIMATE_TIMEOUT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_CLIMATE_TIMEOUT,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): TextSelector(
            TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
        vol.Required(CONF_PIN): PASSWORD_SELECTOR,
    }
)


def _vehicle_title(vehicle: dict[str, Any]) -> str:
    parts = [
        str(vehicle.get(key))
        for key in ("ModelYear", "DivisionName", "ModelCode")
        if vehicle.get(key)
    ]
    return " ".join(parts) or "Honda EV"


def _interval_schema(default: int) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_SCAN_INTERVAL, default=default): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL,
                    max=MAX_SCAN_INTERVAL,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="min",
                )
            ),
        }
    )


class PrologueConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a Honda Prologue."""

    VERSION = 1

    def __init__(self) -> None:
        self._user_input: dict[str, Any] = {}
        self._vehicles: list[dict[str, Any]] = []

    async def _async_login(self, username: str, password: str) -> list[dict[str, Any]]:
        api = HondaApi(async_get_clientsession(self.hass), username, password)
        await api.login()
        return await api.get_vehicles()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for HondaLink login and PIN."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                vehicles = await self._async_login(
                    user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                )
            except HondaAuthError:
                errors["base"] = "invalid_auth"
            except HondaError:
                errors["base"] = "cannot_connect"
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during login")
                errors["base"] = "unknown"
            else:
                if not vehicles:
                    errors["base"] = "no_vehicles"
                else:
                    self._user_input = user_input
                    self._vehicles = vehicles
                    if len(vehicles) == 1:
                        return await self._async_create(vehicles[0])
                    return await self.async_step_vehicle()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_vehicle(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a vehicle when the account has more than one."""
        if user_input is not None:
            vehicle = next(
                v for v in self._vehicles if v.get("VIN") == user_input[CONF_VIN]
            )
            return await self._async_create(vehicle)

        options = [
            SelectOptionDict(value=v["VIN"], label=f"{_vehicle_title(v)} ({v['VIN'][-6:]})")
            for v in self._vehicles
            if v.get("VIN")
        ]
        return self.async_show_form(
            step_id="vehicle",
            data_schema=vol.Schema(
                {vol.Required(CONF_VIN): SelectSelector(SelectSelectorConfig(options=options))}
            ),
        )

    async def _async_create(self, vehicle: dict[str, Any]) -> ConfigFlowResult:
        vin = vehicle["VIN"]
        await self.async_set_unique_id(vin)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=_vehicle_title(vehicle),
            data={
                CONF_USERNAME: self._user_input[CONF_USERNAME],
                CONF_PASSWORD: self._user_input[CONF_PASSWORD],
                CONF_PIN: self._user_input[CONF_PIN],
                CONF_VIN: vin,
                "model_year": vehicle.get("ModelYear"),
                "model": vehicle.get("ModelCode"),
            },
            options={CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL},
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Honda rejected the saved login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the password again."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._async_login(entry.data[CONF_USERNAME], user_input[CONF_PASSWORD])
            except HondaAuthError:
                errors["base"] = "invalid_auth"
            except HondaError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PrologueOptionsFlow()


class PrologueOptionsFlow(OptionsFlow):
    """Change how often the car is checked, or the PIN."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            new_pin = (user_input.pop(CONF_PIN, "") or "").strip()
            if new_pin:
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    data={**self.config_entry.data, CONF_PIN: new_pin},
                )
            user_input[CONF_SCAN_INTERVAL] = int(user_input[CONF_SCAN_INTERVAL])
            user_input[CONF_CLIMATE_TIMEOUT] = int(user_input[CONF_CLIMATE_TIMEOUT])
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        current = int(options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        climate_timeout = int(options.get(CONF_CLIMATE_TIMEOUT, DEFAULT_CLIMATE_TIMEOUT))
        schema = _interval_schema(current).extend(
            {
                vol.Required(CONF_CLIMATE_TIMEOUT, default=climate_timeout): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        max=MAX_CLIMATE_TIMEOUT,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="min",
                    )
                ),
                vol.Optional(CONF_PIN): PASSWORD_SELECTOR,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
