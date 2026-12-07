"""Async client for Honda's EV cloud services.

Ported from the Logue app (https://github.com/mcspencehouse/logue-app,
MIT License) and adapted for Home Assistant: async HTTP via aiohttp,
automatic re-login when the access token expires, and no credential
storage of its own (Home Assistant's config entry holds them).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import time
from typing import Any
import uuid

import aiohttp

from .const import (
    CLIENT_ID,
    CLIENT_SECRET,
    COMMON_HEADERS,
    DASHBOARD_FILTERS,
    IDENTITY_HOST,
    SITE_ID_COMMANDS,
    SITE_ID_TOKEN,
    SITE_ID_VEHICLES,
    SYSTEM_ID_DEALER,
    SYSTEM_ID_HONDALINK,
    WSC_HOST,
)

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
# Honda does not reliably return an expiry; re-login well before an hour.
TOKEN_LIFETIME_SECONDS = 45 * 60

OK_COMMAND_STATUSES = ("IN_PROGRESS", "success", "SUCCESS", "Success")


class HondaError(Exception):
    """Base error for the Honda client."""


class HondaAuthError(HondaError):
    """Login failed (bad email/password or account problem)."""


class HondaConnectionError(HondaError):
    """Honda's servers could not be reached or answered badly."""


class HondaCommandError(HondaError):
    """A remote command was rejected (for example a wrong PIN)."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class HondaApi:
    """Talks to Honda's identity and vehicle web services."""

    def __init__(
        self, session: aiohttp.ClientSession, username: str, password: str
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._access_token: str | None = None
        self._hidas_ident: str | None = None
        self._token_time = 0.0
        self._login_lock = asyncio.Lock()

    # ------------------------------------------------------------------ auth

    async def login(self) -> None:
        """Register this client and get an access token."""
        async with self._login_lock:
            await self._login()

    async def _login(self) -> None:
        try:
            async with self._session.post(
                f"{IDENTITY_HOST}/hidas/rs/client/register",
                data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                if resp.status >= 400:
                    raise HondaConnectionError(
                        f"Client registration failed: HTTP {resp.status}"
                    )
                reg = await resp.json(content_type=None)
            reg_key = (reg or {}).get("clientregistrationkey", {}).get(
                "client_reg_key"
            )
            if not reg_key:
                raise HondaConnectionError("Client registration returned no key")

            async with self._session.post(
                f"{IDENTITY_HOST}/hidas/rs/token/generate",
                data={
                    "client_reg_key": reg_key,
                    "device_description": "HomeAssistant",
                    "username": self._username,
                    "password": self._password,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                body = await resp.json(content_type=None)
                status = resp.status
        except aiohttp.ClientError as err:
            raise HondaConnectionError(f"Cannot reach Honda: {err}") from err
        except asyncio.TimeoutError as err:
            raise HondaConnectionError("Timed out reaching Honda") from err

        if status in (400, 401, 403) or (body or {}).get(
            "request_status"
        ) != "success":
            raise HondaAuthError("Honda rejected the email or password")

        try:
            self._access_token = body["token"]["access_token"]
            self._hidas_ident = body["user"]["hidas_ident"]
        except (KeyError, TypeError) as err:
            raise HondaConnectionError("Unexpected login response") from err
        self._token_time = time.monotonic()
        _LOGGER.debug("Logged in to Honda")

    async def _ensure_token(self) -> None:
        async with self._login_lock:
            if (
                self._access_token is None
                or time.monotonic() - self._token_time > TOKEN_LIFETIME_SECONDS
            ):
                await self._login()

    async def _invalidate_token(self) -> None:
        async with self._login_lock:
            self._access_token = None

    # --------------------------------------------------------------- helpers

    def _headers(self, extra: dict[str, str]) -> dict[str, str]:
        headers = dict(COMMON_HEADERS)
        headers.update(
            {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {self._access_token}",
                "hondaHeaderType.clientType": "Mobile",
                "hondaHeaderType.collectedTimeStamp": _now_iso(),
            }
        )
        headers.update(extra)
        return headers

    def _command_headers(self) -> dict[str, str]:
        return self._headers(
            {
                "hondaHeaderType.version": "1.0",
                "hondaHeaderType.siteId": SITE_ID_COMMANDS,
                "hondaHeaderType.systemId": SYSTEM_ID_HONDALINK,
                "hondaHeaderType.messageId": "S-1",
            }
        )

    async def _request(
        self,
        method: str,
        url: str,
        header_factory,
        json_body: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        """Make an authenticated request, re-logging in once on 401."""
        for attempt in (1, 2):
            await self._ensure_token()
            try:
                async with self._session.request(
                    method,
                    url,
                    headers=header_factory(),
                    json=json_body,
                    timeout=REQUEST_TIMEOUT,
                ) as resp:
                    status = resp.status
                    try:
                        body = await resp.json(content_type=None)
                    except (aiohttp.ContentTypeError, ValueError):
                        body = {"raw": await resp.text()}
            except aiohttp.ClientError as err:
                raise HondaConnectionError(f"Cannot reach Honda: {err}") from err
            except asyncio.TimeoutError as err:
                raise HondaConnectionError("Timed out reaching Honda") from err

            if status == 401 and attempt == 1:
                _LOGGER.debug("Access token rejected, logging in again")
                await self._invalidate_token()
                continue
            return status, body
        return status, body

    # -------------------------------------------------------------- vehicles

    async def get_vehicles(self) -> list[dict[str, Any]]:
        """Return the vehicles on the account."""
        status, data = await self._request(
            "GET",
            f"{WSC_HOST}/REST/NGT/MyVehicle/1.0",
            lambda: self._headers(
                {
                    "hondaHeaderType.version": "2.0",
                    "hondaHeaderType.siteId": SITE_ID_VEHICLES,
                    "hondaHeaderType.messageId": str(uuid.uuid4()),
                    "hondaHeaderType.systemId": SYSTEM_ID_DEALER,
                    "hondaHeaderType.userId": self._hidas_ident or "",
                }
            ),
        )
        if status >= 400 or (data or {}).get("status") != "SUCCESS":
            raise HondaConnectionError(f"Could not list vehicles (HTTP {status})")
        return data.get("vehicleInfo", []) or []

    async def get_cig_token(self, vin: str) -> tuple[str, str]:
        """Return (token, signature) used to open the MQTT connection."""
        status, data = await self._request(
            "POST",
            f"{WSC_HOST}/REST/CIG/services/1.0/token",
            lambda: self._headers(
                {
                    "hondaHeaderType.userId": self._hidas_ident or "",
                    "hondaHeaderType.hidasId": self._hidas_ident or "",
                    "hondaHeaderType.version": "1.0",
                    "hondaHeaderType.messageId": str(uuid.uuid4()).upper(),
                    "hondaHeaderType.systemId": SYSTEM_ID_HONDALINK,
                    "hondaHeaderType.siteId": SITE_ID_TOKEN,
                }
            ),
            {"device": vin},
        )
        if status >= 400 or (data or {}).get("status") != "Success":
            raise HondaConnectionError(f"Could not get MQTT token (HTTP {status})")
        body = data["responseBody"]
        return body["token"], body["tokenSignature"]

    async def request_dashboard(self, vin: str) -> str | None:
        """Ask the car to publish a fresh status update over MQTT."""
        status, data = await self._request(
            "POST",
            f"{WSC_HOST}/REST/NGT/CIG/dbd/async",
            lambda: self._headers(
                {
                    "hondaHeaderType.version": "1.0",
                    "hondaHeaderType.siteId": SITE_ID_COMMANDS,
                    "hondaHeaderType.systemId": SYSTEM_ID_HONDALINK,
                    "hondaHeaderType.messageId": "I-13",
                }
            ),
            {"device": vin, "filters": DASHBOARD_FILTERS},
        )
        if status >= 400 or (data or {}).get("status") != "success":
            raise HondaConnectionError(
                f"Status request was rejected (HTTP {status})"
            )
        return (data.get("responseBody") or {}).get("cigServiceRequestId")

    async def get_climate_status(self, vin: str) -> dict[str, Any]:
        """Return the cabin climate status."""
        status, data = await self._request(
            "GET",
            f"{WSC_HOST}/REST/NGT/getClimateStatus/1.0/{vin}",
            lambda: self._headers(
                {
                    "hondaHeaderType.version": "1.0",
                    "hondaHeaderType.siteId": SITE_ID_COMMANDS,
                    "hondaHeaderType.systemId": SYSTEM_ID_HONDALINK,
                    "hondaHeaderType.messageId": str(uuid.uuid4()),
                }
            ),
        )
        if status >= 400:
            raise HondaConnectionError(f"Climate status failed (HTTP {status})")
        return data or {}

    # -------------------------------------------------------------- commands

    async def _command(
        self, name: str, path: str, payload: dict[str, Any]
    ) -> str | None:
        status, data = await self._request(
            "POST", f"{WSC_HOST}/REST/NGT/{path}", self._command_headers, payload
        )
        if status < 400 and (data or {}).get("status") in OK_COMMAND_STATUSES:
            return ((data or {}).get("responseBody") or {}).get(
                "cigServiceRequestId"
            )
        # Never log the payload: it contains the PIN.
        _LOGGER.warning("%s was rejected by Honda (HTTP %s): %s", name, status, data)
        raise HondaCommandError(f"{name} was rejected by Honda (HTTP {status})")

    async def start_climate(self, vin: str, pin: str, temperature_f: int) -> None:
        """Start cabin climate at the given temperature in °F."""
        await self._command(
            "Start climate",
            "CIG/eng/async/srt",
            {
                "device": vin,
                "extend": False,
                "pin": pin,
                "vehicleControl": {
                    "acSetting": {
                        "acDefSetting": "autoOn",
                        "acTempVal": str(int(temperature_f)),
                    }
                },
            },
        )

    async def stop_climate(self, vin: str, pin: str) -> None:
        """Stop cabin climate."""
        await self._command(
            "Stop climate",
            "CIG/eng/async/sop",
            {
                "device": vin,
                "extend": False,
                "pin": pin,
                "vehicleControl": {
                    "acSetting": {"acDefSetting": "autoOff", "acTempVal": "72"}
                },
            },
        )

    async def lock(self, vin: str, pin: str) -> None:
        """Lock the doors."""
        await self._command(
            "Lock", "CIG/lk/async/alk", {"device": vin, "pin": pin}
        )

    async def unlock(self, vin: str, pin: str) -> None:
        """Unlock the doors."""
        await self._command(
            "Unlock", "CIG/lk/async/dulk", {"device": vin, "pin": pin}
        )

    async def flash_lights(self, vin: str, pin: str) -> None:
        """Flash the lights."""
        await self._command(
            "Flash lights", "CIG/cfhl/async/lgt", {"device": vin, "pin": pin}
        )

    async def sound_horn(self, vin: str, pin: str) -> None:
        """Sound the horn."""
        await self._command(
            "Sound horn", "CIG/cfhl/async/hrn", {"device": vin, "pin": pin}
        )

    async def set_charge_target(self, vin: str, level: int) -> None:
        """Set the target charge level in percent."""
        await self._command(
            "Set charge target",
            "TargetChargeLevel/1.0",
            {"device": vin, "targetChargeLevel": int(level)},
        )
