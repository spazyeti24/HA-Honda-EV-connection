"""Data coordinator: checks the car on the user's schedule or on demand."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import HondaApi, HondaAuthError, HondaCommandError, HondaError
from .const import (
    CLIMATE_OFF_STATES,
    COMMAND_REFRESH_DELAYS,
    CONF_CLIMATE_TIMEOUT,
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_VIN,
    DEFAULT_CLIMATE_TIMEOUT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    TIRE_POSITIONS,
)
from .mqtt import async_fetch_dashboard

_LOGGER = logging.getLogger(__name__)

PLUGGED_VALUES = {"plugged", "connected"}


@dataclass
class VehicleData:
    """Normalised vehicle state."""

    battery_level: int | None = None
    range_miles: float | None = None
    charge_status: str | None = None
    plug_status: str | None = None
    plugged_in: bool | None = None
    charging: bool | None = None
    target_charge_level: int | None = None
    charge_complete: str | None = None
    charge_voltage: float | None = None
    charge_current: float | None = None
    odometer: float | None = None
    odometer_unit: str = "mi"
    tire_pressure_kpa: dict[str, float] = field(default_factory=dict)
    # What the entities show: Honda's report, or OFF once the session has ended.
    climate_status: str | None = None
    # Honda's raw report, which can stay "on" after a session ends.
    climate_reported: str | None = None
    last_updated: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)


def _to_int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _value(container: dict[str, Any], key: str) -> Any:
    item = container.get(key)
    if isinstance(item, dict):
        return item.get("value")
    return item


def parse_dashboard(payload: dict[str, Any], previous: VehicleData) -> VehicleData:
    """Merge a DASHBOARD_ASYNC payload into the previous state.

    Field paths follow the Logue app's dashboard parser.
    """
    reported = (payload.get("state") or {}).get("reported") or {}
    rb: dict[str, Any] = reported.get("responseBody") or {}
    data = VehicleData(**{**previous.__dict__, "tire_pressure_kpa": dict(previous.tire_pressure_kpa)})
    data.raw = rb

    ev = rb.get("evStatus") or {}
    if "soc" in ev:
        data.battery_level = _to_int(ev.get("soc"))
    if "evRange" in ev:
        data.range_miles = _to_float(ev.get("evRange"))

    charge_status = ev.get("chargeStatus")
    plug_status = ev.get("plugStatus")
    if charge_status is not None:
        data.charge_status = str(charge_status).lower()
        data.charging = data.charge_status == "charging"
    if plug_status is not None:
        data.plug_status = str(plug_status).lower()
    if charge_status is not None or plug_status is not None:
        data.plugged_in = (data.plug_status in PLUGGED_VALUES) or (
            data.charge_status in PLUGGED_VALUES | {"charging"}
        )

    charge_mode = rb.get("getChargeMode") or {}
    target = _value(charge_mode, "generalAwayTargetChargeLevel")
    if target is not None:
        data.target_charge_level = _to_int(target)

    if data.charging:
        data.charge_voltage = _to_float(_value(charge_mode, "chargeModeAcVoltage"))
        data.charge_current = _to_float(_value(charge_mode, "chargeModeAcAmperage"))
    elif charge_status is not None:
        data.charge_voltage = None
        data.charge_current = None

    complete = rb.get("hvBatteryChargeCompleteTime") or {}
    day = _value(complete, "hvBatteryChargeCompleteDay")
    hour = _to_int(_value(complete, "hvBatteryChargeCompleteHour"))
    minute = _to_int(_value(complete, "hvBatteryChargeCompleteMinute"))
    if day and hour is not None and minute is not None:
        ampm = "AM" if hour < 12 else "PM"
        hour12 = hour % 12 or 12
        data.charge_complete = f"{day} {hour12}:{minute:02d} {ampm}"
    elif complete:
        data.charge_complete = None

    odometer = rb.get("odometer") or {}
    if odometer.get("value") is not None:
        data.odometer = _to_float(odometer.get("value"))
        unit = str(odometer.get("unit", "Miles")).lower()
        data.odometer_unit = "km" if "km" in unit else "mi"

    tires = rb.get("tireStatus") or {}
    for pos in TIRE_POSITIONS:
        kpa = _to_float(((tires.get(pos) or {}).get("pressureData") or {}).get("value"))
        if kpa:
            data.tire_pressure_kpa[pos] = kpa

    precond = _value(charge_mode, "cabinPrecondRequest")
    if precond:
        data.climate_status = data.climate_reported = str(precond).upper()

    data.last_updated = dt_util.utcnow()
    return data


class PrologueCoordinator(DataUpdateCoordinator[VehicleData]):
    """Fetches vehicle data on a user-chosen interval (or only on demand)."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, api: HondaApi) -> None:
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.data[CONF_VIN]}",
            update_interval=self._interval(minutes),
        )
        self.api = api
        self.vin: str = entry.data[CONF_VIN]
        self.climate_temperature: float | None = None
        self._pending_refreshes: list[CALLBACK_TYPE] = []
        # When the current climate session started (Start press, or the first
        # "on" report after an "off"). None while Honda reports climate off.
        self._climate_on_since: datetime | None = None
        self._cancel_climate_expiry: CALLBACK_TYPE | None = None

    @property
    def pin(self) -> str:
        """The vehicle PIN (read live so option changes apply immediately)."""
        return self.config_entry.data.get(CONF_PIN, "")

    @staticmethod
    def _interval(minutes: float | int) -> timedelta | None:
        minutes = int(minutes or 0)
        return timedelta(minutes=minutes) if minutes > 0 else None

    @property
    def scan_interval_minutes(self) -> int:
        return int(self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))

    @property
    def climate_timeout(self) -> timedelta | None:
        """How long an "on" climate report is trusted (None = always)."""
        minutes = int(
            self.config_entry.options.get(CONF_CLIMATE_TIMEOUT, DEFAULT_CLIMATE_TIMEOUT)
        )
        return timedelta(minutes=minutes) if minutes > 0 else None

    @callback
    def _effective_climate(self, reported: str | None) -> str | None:
        """Turn Honda's climate report into what the entities should show.

        Honda can keep reporting climate as on after a remote session ends, so
        an "on" report only counts until the session would have timed out.
        """
        if self._cancel_climate_expiry:
            self._cancel_climate_expiry()
            self._cancel_climate_expiry = None
        if reported is None or reported in CLIMATE_OFF_STATES:
            self._climate_on_since = None
            return reported

        now = dt_util.utcnow()
        if self._climate_on_since is None:
            self._climate_on_since = now
        timeout = self.climate_timeout
        if timeout is None:
            return reported
        ends = self._climate_on_since + timeout
        if now >= ends:
            return "OFF"
        self._cancel_climate_expiry = async_call_later(
            self.hass, (ends - now).total_seconds(), self._climate_session_ended
        )
        return reported

    @callback
    def _climate_session_ended(self, _now: datetime) -> None:
        """The session has timed out: show climate as off without asking the car."""
        self._cancel_climate_expiry = None
        self.apply_climate_timeout()

    @callback
    def apply_climate_timeout(self) -> None:
        """Re-check the climate session (after it times out or the setting changes)."""
        if self.data is None:
            return
        self.data.climate_status = self._effective_climate(self.data.climate_reported)
        self.async_update_listeners()

    @callback
    def apply_scan_interval(self, minutes: int) -> None:
        """Change how often the car is checked (0 = manual only)."""
        self.update_interval = self._interval(minutes)
        _LOGGER.debug("Update interval set to %s minutes", minutes)
        # Drop the old timer, then re-arm with the new interval (none = manual).
        self._async_unsub_refresh()
        self._schedule_refresh()

    async def _async_update_data(self) -> VehicleData:
        previous = self.data or VehicleData()
        try:
            payload = await async_fetch_dashboard(self.hass, self.api, self.vin)
        except HondaAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HondaError as err:
            if self.data is not None:
                # Keep showing the last known values; the car may be asleep.
                _LOGGER.warning("Could not update car status: %s", err)
                return self.data
            raise UpdateFailed(str(err)) from err

        data = parse_dashboard(payload, previous)

        try:
            climate = await self.api.get_climate_status(self.vin)
            status = climate.get("climateStatus") if isinstance(climate, dict) else None
            if status:
                data.climate_status = data.climate_reported = str(status).upper()
        except HondaError as err:
            _LOGGER.debug("Climate status unavailable: %s", err)

        data.climate_status = self._effective_climate(data.climate_reported)
        return data

    async def async_start_climate(self, temperature: int) -> None:
        """Start cabin climate. A new session starts now, even if Honda still
        reports the last one as on."""
        await self.async_run_command(
            "Start climate",
            lambda: self.api.start_climate(self.vin, self.pin, temperature),
        )
        self._climate_on_since = dt_util.utcnow()

    async def async_run_command(
        self, name: str, command: Callable[[], Awaitable[None]]
    ) -> None:
        """Run a remote command, then re-check the car a little later."""
        try:
            await command()
        except HondaAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(f"{name} failed: Honda login expired") from err
        except HondaCommandError as err:
            raise HomeAssistantError(
                f"{name} failed. Check the PIN in the integration options."
            ) from err
        except HondaError as err:
            raise HomeAssistantError(f"{name} failed: {err}") from err
        self._schedule_followup_refreshes()

    @callback
    def _schedule_followup_refreshes(self) -> None:
        for cancel in self._pending_refreshes:
            cancel()
        self._pending_refreshes = []

        @callback
        def _refresh(_now: datetime) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        for delay in COMMAND_REFRESH_DELAYS:
            self._pending_refreshes.append(async_call_later(self.hass, delay, _refresh))

    async def async_shutdown(self) -> None:
        for cancel in self._pending_refreshes:
            cancel()
        self._pending_refreshes = []
        if self._cancel_climate_expiry:
            self._cancel_climate_expiry()
            self._cancel_climate_expiry = None
        await super().async_shutdown()
