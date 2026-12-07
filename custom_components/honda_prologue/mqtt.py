"""Fetch the vehicle status ("dashboard") over Honda's AWS IoT MQTT channel.

The flow mirrors the Logue app (https://github.com/mcspencehouse/logue-app,
MIT License): get a CIG token, open a WebSocket MQTT connection to AWS IoT,
subscribe to the car's DASHBOARD_ASYNC shadow topic, ask Honda's REST API
for a dashboard refresh, then wait for the car's answer on that topic.

Instead of holding a connection open all the time, Home Assistant opens it
only for each check and closes it again, so the car is only asked for data
as often as the user's chosen update interval (or when they press Refresh).
"""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
import time
from typing import Any

import paho.mqtt.client as mqtt

from homeassistant.core import HomeAssistant

from .api import HondaApi, HondaConnectionError
from .const import DASHBOARD_TIMEOUT, MQTT_AUTHORIZER_NAME, MQTT_HOST, MQTT_PORT

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT = 20


def _reason_failed(reason_code: Any) -> bool:
    """True if a paho reason code means failure."""
    is_failure = getattr(reason_code, "is_failure", None)
    if is_failure is not None:
        return bool(is_failure)
    return reason_code != 0


class _DashboardSession:
    """One short-lived MQTT connection used to receive a single update."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        vin: str,
        token: str,
        signature: str,
    ) -> None:
        self._loop = loop
        self.topic = f"$aws/things/thing_{vin}/shadow/name/DASHBOARD_ASYNC/update"
        self.connected: asyncio.Future[None] = loop.create_future()
        self.subscribed: asyncio.Future[None] = loop.create_future()
        self.message: asyncio.Future[dict[str, Any]] = loop.create_future()
        self.closing = False

        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"paho{int(time.time() * 1000)}",
            transport="websockets",
        )
        # Creating the SSL context reads certificate files, so this whole
        # constructor runs in an executor thread.
        client.tls_set_context(ssl.create_default_context())
        client.ws_set_options(
            path="/mqtt",
            headers={
                "User-Agent": "?SDK=Android&Version=2.75.0",
                "X-Amz-CustomAuthorizer-Signature": signature,
                "prod_key": token,
                "X-Amz-CustomAuthorizer-Name": MQTT_AUTHORIZER_NAME,
            },
        )
        client.on_connect = self._on_connect
        client.on_subscribe = self._on_subscribe
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        self.client = client

    # Callbacks run on paho's network thread; hand results to the event loop.
    def _resolve(self, fut: asyncio.Future, result: Any = None, exc=None) -> None:
        def _set() -> None:
            if fut.done():
                return
            if exc is not None:
                fut.set_exception(exc)
            else:
                fut.set_result(result)

        self._loop.call_soon_threadsafe(_set)

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if _reason_failed(reason_code):
            self._resolve(
                self.connected,
                exc=HondaConnectionError(f"MQTT connection refused: {reason_code}"),
            )
            return
        self._resolve(self.connected)
        client.subscribe(self.topic, qos=1)

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties) -> None:
        if reason_codes and all(_reason_failed(rc) for rc in reason_codes):
            self._resolve(
                self.subscribed,
                exc=HondaConnectionError("MQTT subscription refused"),
            )
            return
        self._resolve(self.subscribed)

    def _on_message(self, client, userdata, msg) -> None:
        try:
            data = json.loads(msg.payload.decode())
        except (ValueError, UnicodeDecodeError):
            _LOGGER.debug("Ignoring non-JSON MQTT message on %s", msg.topic)
            return
        reported = (data.get("state") or {}).get("reported") or {}
        body = reported.get("responseBody")
        if not body:
            # Progress/acknowledgement messages carry no vehicle data yet.
            _LOGGER.debug("MQTT update without vehicle data: %s", reported.keys())
            return
        self._resolve(self.message, data)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        _LOGGER.debug("MQTT disconnected: %s", reason_code)
        if self.closing:
            return
        err = HondaConnectionError(f"MQTT disconnected: {reason_code}")
        for fut in (self.connected, self.subscribed, self.message):
            self._resolve(fut, exc=err)

    def start(self) -> None:
        self.client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
        self.client.loop_start()

    def stop(self) -> None:
        self.closing = True
        try:
            self.client.disconnect()
        finally:
            self.client.loop_stop()


async def async_fetch_dashboard(
    hass: HomeAssistant, api: HondaApi, vin: str
) -> dict[str, Any]:
    """Return one fresh dashboard payload from the car."""
    token, signature = await api.get_cig_token(vin)
    loop = asyncio.get_running_loop()

    session: _DashboardSession = await hass.async_add_executor_job(
        _DashboardSession, loop, vin, token, signature
    )
    await hass.async_add_executor_job(session.start)
    try:
        async with asyncio.timeout(CONNECT_TIMEOUT):
            await session.connected
            await session.subscribed
        _LOGGER.debug("MQTT ready, requesting dashboard")
        await api.request_dashboard(vin)
        async with asyncio.timeout(DASHBOARD_TIMEOUT):
            return await session.message
    except TimeoutError as err:
        raise HondaConnectionError(
            "The car did not answer in time (it may be asleep or out of signal)"
        ) from err
    finally:
        await hass.async_add_executor_job(session.stop)
        for fut in (session.connected, session.subscribed, session.message):
            if fut.done() and not fut.cancelled():
                fut.exception()  # mark retrieved so asyncio doesn't warn
