"""Constants for the Honda Prologue integration.

Endpoint, header and client values are taken from the Logue app
(https://github.com/mcspencehouse/logue-app, MIT License).
"""

from __future__ import annotations

DOMAIN = "honda_prologue"
MANUFACTURER = "Honda"

# Config entry keys
CONF_PIN = "pin"
CONF_VIN = "vin"

# Option keys
CONF_SCAN_INTERVAL = "scan_interval"  # minutes, 0 = manual only
DEFAULT_SCAN_INTERVAL = 30
MIN_SCAN_INTERVAL = 0
MAX_SCAN_INTERVAL = 1440

# Honda's servers can keep reporting climate as on after a remote session has
# ended. An "on" report is trusted for this many minutes after the session
# started; 0 = always trust Honda. Honda documents remote start as running for
# up to 60 minutes.
CONF_CLIMATE_TIMEOUT = "climate_timeout"
DEFAULT_CLIMATE_TIMEOUT = 60
MAX_CLIMATE_TIMEOUT = 120
CLIMATE_OFF_STATES = ("OFF", "UNKNOWN")

DEFAULT_CLIMATE_TEMP_F = 72
MIN_CLIMATE_TEMP_F = 60
MAX_CLIMATE_TEMP_F = 85

# Seconds to wait for the car to answer a status request over MQTT
DASHBOARD_TIMEOUT = 60
# Seconds after a command before checking the car again
COMMAND_REFRESH_DELAYS = (30, 90)

# Honda Identity Service (HIDAS)
IDENTITY_HOST = "https://identity.services.honda.com"
CLIENT_ID = "AcuraEVAndroidAppPrOd0083"
CLIENT_SECRET = "q4w5hzeqkFVMPQaeKuil"

# Honda web services
WSC_HOST = "https://wsc.hondaweb.com"

# AWS IoT MQTT endpoint used by the vehicle "digital twin"
MQTT_HOST = "am7ptks1rwalc-ats.iot.us-east-2.amazonaws.com"
MQTT_PORT = 443
MQTT_AUTHORIZER_NAME = "CPSD-IOT-CustAuthorizer-prod"

COMMON_HEADERS = {
    "hondaHeaderType.country_code": "US",
    "hondaHeaderType.language_code": "en",
    "hondaHeaderType.businessId": "ACURA EV",
    "User-Agent": "okhttp/4.12.0",
}

SITE_ID_VEHICLES = "00e0e97f0fb543208a918fc946dea334"
SITE_ID_TOKEN = "b407a3025b374f668475e97d2e750816"
SITE_ID_COMMANDS = "18d216af12884813987e6b7f75a005a1"
SYSTEM_ID_DEALER = "com.honda.dealer.cv_android"
SYSTEM_ID_HONDALINK = "com.honda.hondalink.cv_android"

DASHBOARD_FILTERS = [
    "DigitalTwin",
    "EV BATTERY LEVEL",
    "EV CHARGE STATE",
    "EV PLUG STATE",
    "EV PLUG VOLTAGE",
    "GET COMMUTE SCHEDULE",
    "HIGH VOLTAGE BATTERY PRECONDITIONING STATUS",
    "VEHICLE RANGE",
    "odometer",
    "tireStatus",
    "HV BATTERY CHARGE COMPLETE TIME",
    "TARGET CHARGE LEVEL SETTINGS",
    "GET CHARGE MODE",
    "CABIN PRECONDITIONING TEMP CUSTOM SETTING",
    "CHARGER POWER LEVEL",
    "HANDS FREE CALLING",
    "ENERGY EFFICIENCY",
]

TIRE_POSITIONS = {
    "frontLeft": "Tire pressure front left",
    "frontRight": "Tire pressure front right",
    "rearLeft": "Tire pressure rear left",
    "rearRight": "Tire pressure rear right",
}

SERVICE_START_CLIMATE = "start_climate"
ATTR_TEMPERATURE = "temperature"
