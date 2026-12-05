"""Helper facade re-exporting query, output priority, sensor lookup, and direct command utilities."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from custom_components.dess_monitor.api.commands.direct_commands import (
    decode_direct_response,
    get_command_hex,
)
from custom_components.dess_monitor.api.output_priority import (
    OUTPUT_PRIORITY_DEVCODE_FALLBACKS,
    OUTPUT_PRIORITY_LABEL_MAP,
    VALID_OUTPUT_PRIORITY_OPTIONS,
    derive_output_priority_options,
    get_inverter_output_priority as _get_inverter_output_priority,
    get_output_priority_items,
    normalize_output_priority_label,
    resolve_output_priority_fallback,
    resolve_output_priority_write_target,
    set_inverter_output_priority as _set_inverter_output_priority,
)
from custom_components.dess_monitor.api.query import (
    find_ctrl_field_id,
    resolve_param,
    safe_float,
)
from custom_components.dess_monitor.api.resolvers.data_keys_map import SENSOR_KEYS_MAP

try:
    from custom_components.dess_monitor.api import (
        get_device_ctrl_value,
        send_device_direct_command,
        set_ctrl_device_param,
    )
except ModuleNotFoundError:
    set_ctrl_device_param = None  # type: ignore[assignment]
    get_device_ctrl_value = None  # type: ignore[assignment]
    send_device_direct_command = None  # type: ignore[assignment]


def get_sensor_value_simple_entry(
    name: str,
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> tuple[str, Any, Any] | None:
    """Look up a sensor entry using candidate keys from ``SENSOR_KEYS_MAP[name]``.

    Returns a 3-tuple ``(matched_key, value, unit)`` or ``None`` if not found.
    Checks ``id`` entries, active ``par`` entries (``status != 0``), and
    ``device_extra.ctrl_values`` fallback in candidate key order.
    """
    keys = SENSOR_KEYS_MAP.get(name, [])
    device_extra = data.get("device_extra") if isinstance(data, Mapping) else None
    ctrl_values = (
        device_extra.get("ctrl_values") if isinstance(device_extra, Mapping) else None
    )
    if not isinstance(ctrl_values, Mapping):
        ctrl_values = {}

    for key in keys:
        res = resolve_param(data, {"id": key}, case_insensitive=True)
        if isinstance(res, Mapping):
            val = res.get("val")
            if val is not None:
                return str(res.get("id", key)), val, res.get("unit")

        par_matches = resolve_param(
            data, {"par": key}, case_insensitive=True, find_all=True
        )
        if isinstance(par_matches, list):
            for res in par_matches:
                if isinstance(res, Mapping) and res.get("status", 1) != 0:
                    val = res.get("val")
                    if val is not None:
                        return str(res.get("par", key)), val, res.get("unit")

        if key in ctrl_values and ctrl_values.get(key) is not None:
            return key, str(ctrl_values.get(key)), None

    return None


def get_sensor_value_simple(
    name: str,
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> Any:
    """Look up a sensor's raw value using ``SENSOR_KEYS_MAP[name]``."""
    entry = get_sensor_value_simple_entry(name, data, device_data)
    return entry[1] if entry is not None else None


def resolve_ctrl_field_id(ctrl_fields: Any, sensor_key: str) -> str | None:
    """Resolve the control field ``id`` for a logical ``sensor_key``."""
    return find_ctrl_field_id(ctrl_fields, SENSOR_KEYS_MAP.get(sensor_key, ()))


async def set_inverter_output_priority(
    token: str,
    secret: str,
    device_data: Mapping[str, Any],
    value: str,
    ctrl_fields: Any = None,
    *,
    session: Any = None,
) -> Any:
    """Set inverter output priority, preserving module-level ``set_ctrl_device_param`` indirection."""
    if set_ctrl_device_param is None:
        raise RuntimeError("aiohttp/homeassistant dependencies not available")
    return await _set_inverter_output_priority(
        token,
        secret,
        device_data,
        value,
        ctrl_fields=ctrl_fields,
        set_ctrl_fn=set_ctrl_device_param,
        session=session,
    )


async def get_inverter_output_priority(
    token: str,
    secret: str,
    ctrl_fields: Any,
    device_data: Mapping[str, Any],
    *,
    session: Any = None,
) -> str | None:
    """Get inverter output priority, preserving module-level ``get_device_ctrl_value`` indirection."""
    if get_device_ctrl_value is None:
        raise RuntimeError("aiohttp/homeassistant dependencies not available")
    return await _get_inverter_output_priority(
        token,
        secret,
        ctrl_fields,
        device_data,
        get_ctrl_fn=get_device_ctrl_value,
        session=session,
    )


async def get_direct_data(
    token: str,
    secret: str,
    device_data: Mapping[str, Any],
    cmd_name: str,
    *,
    session: Any = None,
) -> dict[str, Any]:
    """Execute a direct inverter command and decode its hex response."""
    if send_device_direct_command is None:
        raise RuntimeError("aiohttp/homeassistant dependencies not available")
    command_hex = get_command_hex(cmd_name)
    if session is not None:
        result = await send_device_direct_command(
            token, secret, device_data, command_hex, session=session
        )
    else:
        result = await send_device_direct_command(
            token, secret, device_data, command_hex
        )
    raw_dat = result.get("dat") if isinstance(result, Mapping) else None
    return decode_direct_response(cmd_name, raw_dat)


__all__ = [
    "OUTPUT_PRIORITY_DEVCODE_FALLBACKS",
    "OUTPUT_PRIORITY_LABEL_MAP",
    "VALID_OUTPUT_PRIORITY_OPTIONS",
    "derive_output_priority_options",
    "find_ctrl_field_id",
    "get_direct_data",
    "get_inverter_output_priority",
    "get_output_priority_items",
    "get_sensor_value_simple",
    "get_sensor_value_simple_entry",
    "normalize_output_priority_label",
    "resolve_ctrl_field_id",
    "resolve_output_priority_fallback",
    "resolve_output_priority_write_target",
    "resolve_param",
    "safe_float",
    "set_inverter_output_priority",
]
