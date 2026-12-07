"""Tests for the Honda Prologue integration (Honda's cloud is mocked)."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.honda_prologue.api import HondaAuthError, HondaConnectionError
from custom_components.honda_prologue.const import (
    CONF_PIN,
    CONF_SCAN_INTERVAL,
    CONF_VIN,
    DOMAIN,
)
from custom_components.honda_prologue.coordinator import VehicleData, parse_dashboard

VIN = "3HGTESTVIN0000001"

PAYLOAD = {
    "state": {
        "reported": {
            "responseBody": {
                "evStatus": {
                    "soc": "63",
                    "evRange": "181.5",
                    "chargeStatus": "charging",
                    "plugStatus": "plugged",
                },
                "getChargeMode": {
                    "generalAwayTargetChargeLevel": {"value": "80"},
                    "chargeModeAcVoltage": {"value": "240"},
                    "chargeModeAcAmperage": {"value": "32"},
                    "cabinPrecondRequest": {"value": "OFF"},
                },
                "hvBatteryChargeCompleteTime": {
                    "hvBatteryChargeCompleteDay": {"value": "Mon"},
                    "hvBatteryChargeCompleteHour": {"value": "6"},
                    "hvBatteryChargeCompleteMinute": {"value": "5"},
                },
                "odometer": {"value": "12345", "unit": "Miles"},
                "tireStatus": {
                    "frontLeft": {"pressureData": {"value": "262"}},
                    "frontRight": {"pressureData": {"value": "262"}},
                    "rearLeft": {"pressureData": {"value": "255"}},
                    "rearRight": {"pressureData": {"value": "255"}},
                },
            }
        }
    }
}

ENTRY_DATA = {
    CONF_USERNAME: "me@example.com",
    CONF_PASSWORD: "secret",
    CONF_PIN: "1234",
    CONF_VIN: VIN,
    "model": "PROLOGUE",
}


def test_parse_dashboard():
    data = parse_dashboard(PAYLOAD, VehicleData())
    assert data.battery_level == 63
    assert data.range_miles == 181.5
    assert data.charging is True
    assert data.plugged_in is True
    assert data.target_charge_level == 80
    assert data.charge_voltage == 240
    assert data.charge_current == 32
    assert data.charge_complete == "Mon 6:05 AM"
    assert data.odometer == 12345
    assert data.tire_pressure_kpa["rearLeft"] == 255
    assert data.climate_status == "OFF"


def test_parse_partial_keeps_previous():
    first = parse_dashboard(PAYLOAD, VehicleData())
    partial = {
        "state": {
            "reported": {
                "responseBody": {
                    "evStatus": {"chargeStatus": "unconnected", "plugStatus": "unplugged"}
                }
            }
        }
    }
    second = parse_dashboard(partial, first)
    assert second.battery_level == 63  # kept
    assert second.plugged_in is False
    assert second.charging is False
    assert second.charge_voltage is None


async def test_config_flow(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    with patch(
        "custom_components.honda_prologue.config_flow.HondaApi.login",
        AsyncMock(side_effect=HondaAuthError),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "me@example.com", CONF_PASSWORD: "bad", CONF_PIN: "1234"},
        )
    assert result["errors"] == {"base": "invalid_auth"}

    with patch(
        "custom_components.honda_prologue.config_flow.HondaApi.login", AsyncMock()
    ), patch(
        "custom_components.honda_prologue.config_flow.HondaApi.get_vehicles",
        AsyncMock(
            return_value=[
                {"VIN": VIN, "ModelYear": "2024", "DivisionName": "Honda", "ModelCode": "Prologue"}
            ]
        ),
    ), patch(
        "custom_components.honda_prologue.async_setup_entry", AsyncMock(return_value=True)
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: "me@example.com", CONF_PASSWORD: "secret", CONF_PIN: "1234"},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "2024 Honda Prologue"
    assert result["data"][CONF_VIN] == VIN
    assert result["options"][CONF_SCAN_INTERVAL] == 30


@pytest.fixture
def fetch():
    with patch(
        "custom_components.honda_prologue.coordinator.async_fetch_dashboard",
        AsyncMock(return_value=PAYLOAD),
    ) as mock, patch(
        "custom_components.honda_prologue.coordinator.HondaApi.get_climate_status",
        AsyncMock(return_value={"climateStatus": "OFF"}),
        create=True,
    ):
        yield mock


async def _setup(hass, options=None):
    from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=VIN,
        title="2024 Honda Prologue",
        data=ENTRY_DATA,
        options=options if options is not None else {CONF_SCAN_INTERVAL: 30},
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.honda_prologue.api.HondaApi.get_climate_status",
        AsyncMock(return_value={"climateStatus": "OFF"}),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def test_setup_entities(hass: HomeAssistant, fetch):
    entry = await _setup(hass)
    ent_reg = er.async_get(hass)

    def state(key, domain="sensor"):
        entity_id = ent_reg.async_get_entity_id(domain, DOMAIN, f"{VIN}_{key}")
        assert entity_id, key
        return hass.states.get(entity_id)

    assert state("battery_level").state == "63"
    assert state("range").state == "181.5"
    assert state("charge_status").state == "Charging"
    assert state("charge_complete").state == "Mon 6:05 AM"
    assert state("plugged_in", "binary_sensor").state == "on"
    assert state("charging", "binary_sensor").state == "on"
    assert state("climate_on", "binary_sensor").state == "off"
    assert state("update_interval", "number").state == "30"
    assert state("climate_temperature", "number").state == "72"
    assert state("refresh", "button") is not None
    assert state("start_climate", "button") is not None
    assert fetch.call_count == 1
    assert entry.runtime_data.update_interval == timedelta(minutes=30)


async def test_refresh_button_and_manual_mode(hass: HomeAssistant, fetch):
    entry = await _setup(hass)
    ent_reg = er.async_get(hass)
    interval = ent_reg.async_get_entity_id("number", DOMAIN, f"{VIN}_update_interval")
    refresh = ent_reg.async_get_entity_id("button", DOMAIN, f"{VIN}_refresh")

    # Switch to manual only
    await hass.services.async_call(
        "number", "set_value", {"entity_id": interval, "value": 0}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_SCAN_INTERVAL] == 0
    assert entry.runtime_data.update_interval is None
    assert hass.states.get(interval).state == "0"

    # Nothing happens on a timer any more
    calls = fetch.call_count
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=3))
    await hass.async_block_till_done()
    assert fetch.call_count == calls

    # Refresh button still works
    await hass.services.async_call(
        "button", "press", {"entity_id": refresh}, blocking=True
    )
    await hass.async_block_till_done()
    assert fetch.call_count == calls + 1

    # Back to every 15 minutes
    await hass.services.async_call(
        "number", "set_value", {"entity_id": interval, "value": 15}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(minutes=15)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=16))
    await hass.async_block_till_done()
    assert fetch.call_count == calls + 2


async def test_start_climate_uses_temperature(hass: HomeAssistant, fetch):
    await _setup(hass)
    ent_reg = er.async_get(hass)
    temp = ent_reg.async_get_entity_id("number", DOMAIN, f"{VIN}_climate_temperature")
    start = ent_reg.async_get_entity_id("button", DOMAIN, f"{VIN}_start_climate")
    await hass.services.async_call(
        "number", "set_value", {"entity_id": temp, "value": 75}, blocking=True
    )
    with patch(
        "custom_components.honda_prologue.api.HondaApi.start_climate", AsyncMock()
    ) as start_mock:
        await hass.services.async_call(
            "button", "press", {"entity_id": start}, blocking=True
        )
    start_mock.assert_awaited_once_with(VIN, "1234", 75)


async def test_start_climate_action(hass: HomeAssistant, fetch):
    await _setup(hass)
    from homeassistant.helpers import device_registry as dr

    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, VIN)})
    with patch(
        "custom_components.honda_prologue.api.HondaApi.start_climate", AsyncMock()
    ) as start_mock:
        await hass.services.async_call(
            DOMAIN,
            "start_climate",
            {"device_id": device.id, "temperature": 70},
            blocking=True,
        )
    start_mock.assert_awaited_once_with(VIN, "1234", 70)


async def test_car_asleep_keeps_last_values(hass: HomeAssistant, fetch):
    entry = await _setup(hass)
    fetch.side_effect = HondaConnectionError("asleep")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    ent_reg = er.async_get(hass)
    battery = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{VIN}_battery_level")
    assert hass.states.get(battery).state == "63"


async def test_first_check_fails_buttons_still_work(hass: HomeAssistant):
    with patch(
        "custom_components.honda_prologue.coordinator.async_fetch_dashboard",
        AsyncMock(side_effect=HondaConnectionError("asleep")),
    ):
        await _setup(hass)
        ent_reg = er.async_get(hass)
        refresh = ent_reg.async_get_entity_id("button", DOMAIN, f"{VIN}_refresh")
        battery = ent_reg.async_get_entity_id("sensor", DOMAIN, f"{VIN}_battery_level")
        assert hass.states.get(refresh).state != "unavailable"
        assert hass.states.get(battery).state == "unavailable"


async def test_mqtt_session_flow(hass: HomeAssistant):
    """Simulate paho callbacks and the full fetch sequence."""
    import json as _json
    from types import SimpleNamespace

    from paho.mqtt.reasoncodes import ReasonCode
    from paho.mqtt.packettypes import PacketTypes

    from custom_components.honda_prologue import mqtt as m

    api = SimpleNamespace(
        get_cig_token=AsyncMock(return_value=("tok", "sig")),
        request_dashboard=AsyncMock(),
    )
    ok = ReasonCode(PacketTypes.CONNACK, identifier=0)
    sessions = []

    def fake_start(self):
        sessions.append(self)
        loop_cb = self._loop.call_soon_threadsafe
        loop_cb(lambda: self._on_connect(self.client, None, None, ok, None))
        loop_cb(lambda: self._on_subscribe(self.client, None, 1, [ReasonCode(PacketTypes.SUBACK, identifier=1)], None))

    async def deliver():
        # Progress message without data is ignored, then the real one arrives.
        while not api.request_dashboard.await_count:
            await asyncio.sleep(0)
        s = sessions[0]
        s._on_message(None, None, SimpleNamespace(topic=s.topic, payload=_json.dumps({"state": {"reported": {"status": "IN_PROGRESS"}}}).encode()))
        s._on_message(None, None, SimpleNamespace(topic=s.topic, payload=_json.dumps(PAYLOAD).encode()))

    import asyncio

    with patch.object(m._DashboardSession, "start", fake_start), patch.object(
        m._DashboardSession, "stop", lambda self: setattr(self, "closing", True)
    ):
        task = asyncio.create_task(deliver())
        result = await m.async_fetch_dashboard(hass, api, VIN)
        await task
    assert result == PAYLOAD
    assert sessions[0].topic == f"$aws/things/thing_{VIN}/shadow/name/DASHBOARD_ASYNC/update"
    api.request_dashboard.assert_awaited_once_with(VIN)


async def test_mqtt_timeout(hass: HomeAssistant):
    from types import SimpleNamespace

    from custom_components.honda_prologue import mqtt as m

    api = SimpleNamespace(
        get_cig_token=AsyncMock(return_value=("tok", "sig")),
        request_dashboard=AsyncMock(),
    )
    with patch.object(m._DashboardSession, "start", lambda self: None), patch.object(
        m._DashboardSession, "stop", lambda self: None
    ), patch.object(m, "CONNECT_TIMEOUT", 0.05):
        with pytest.raises(HondaConnectionError):
            await m.async_fetch_dashboard(hass, api, VIN)
