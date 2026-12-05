"""Constants for the DESS Monitor integration."""

from __future__ import annotations

DOMAIN = "dess_monitor"
MANUFACTURER = "DESS Monitor"

# Config entry data keys
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_PASSWORD_HASH = "password_hash"

# Config entry option keys
CONF_DEVICES = "devices"
CONF_DYNAMIC_SETTINGS = "dynamic_settings"
CONF_RAW_SENSORS = "raw_sensors"
CONF_DIRECT_REQUEST_PROTOCOL = "direct_request_protocol"

OPTION_KEYS: tuple[str, ...] = (
    CONF_DYNAMIC_SETTINGS,
    CONF_DIRECT_REQUEST_PROTOCOL,
    CONF_DEVICES,
    CONF_RAW_SENSORS,
)

# Polling, timeouts, and caching
DEFAULT_MAIN_SCAN_INTERVAL = 60
DEFAULT_DIRECT_SCAN_INTERVAL = 10
DYNAMIC_SETTING_CACHE_TTL = 300
TOKEN_REFRESH_MARGIN_SECONDS = 3600

MAIN_COORDINATOR_TIMEOUT = 120
DIRECT_COORDINATOR_TIMEOUT = 30

# Device status and extra control IDs
DEVICE_STATUS_OFFLINE = 1
EXTRA_CTRL_VALUE_IDS: tuple[str, ...] = ("bat_eybond_ctrl_75",)
