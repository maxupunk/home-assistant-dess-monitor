"""Diagnostics support for the DESS Monitor integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from . import HubConfigEntry
from .const import CONF_DEVICES, CONF_PASSWORD_HASH, CONF_USERNAME

TO_REDACT_CONFIG: set[str] = {
    "title",
    "email",
    CONF_USERNAME,
    CONF_PASSWORD_HASH,
    CONF_DEVICES,
    "token",
    "secret",
}

TO_REDACT_DEVICE: set[str] = {
    "devalias",
    "pn",
    "sn",
    "collalias",
    "usr",
    "uid",
    "token",
    "secret",
    "serial_number",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: HubConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a config entry with sensitive fields redacted."""
    return {
        "config_entry": async_redact_data(
            {
                "title": entry.title,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            TO_REDACT_CONFIG,
        ),
    }


async def async_get_device_diagnostics(
    hass: HomeAssistant,
    entry: HubConfigEntry,
    device: DeviceEntry,
) -> dict[str, Any]:
    """Return diagnostics for a device entry with sensitive fields redacted."""
    coordinator_data = (entry.runtime_data.coordinator.data or {}).get(device.model, {})
    direct_coordinator = entry.runtime_data.direct_coordinator
    direct_data = (
        (direct_coordinator.data or {}).get(device.model, {})
        if direct_coordinator is not None
        else {}
    )

    return {
        "device": {
            "devcode": device.hw_version,
            "data": async_redact_data(coordinator_data, TO_REDACT_DEVICE),
            "direct_data": async_redact_data(direct_data, TO_REDACT_DEVICE),
        }
    }
