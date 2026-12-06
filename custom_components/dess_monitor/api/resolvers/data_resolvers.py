"""Declarative and domain-specific telemetry resolvers for DESS Monitor payloads."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Final

from custom_components.dess_monitor.api.helpers import (
    get_sensor_value_simple,
    get_sensor_value_simple_entry,
    safe_float,
)

ResolverFn = Callable[[Mapping[str, Any], Mapping[str, Any] | None], Any]

_SIGNED_BATTERY_CURRENT_KEYS: Final[frozenset[str]] = frozenset(
    {"bt_eybond_read_29", "battery current"}
)

CHARGE_PRIORITY_NUMERIC_MAP: Final[dict[str, str]] = {
    "0": "Utility First",
    "1": "PV First",
    "2": "PV Is At The Same Level As Utility",
    "3": "PV Is At The Same Level As Utility",
}

CHARGE_PRIORITY_LABEL_MAP: Final[dict[str, str]] = {
    # Legacy format (devcode 2341)
    "solar priority": "PV First",
    "solar and mains": "PV Is At The Same Level As Utility",
    "solar only": "Only PV",
    # New format (devcode 2376 and similar)
    "utility first": "Utility First",
    "pv first": "PV First",
    "pv is at the same level as utility": "PV Is At The Same Level As Utility",
    "pv is at the same level as mains": "PV Is At The Same Level As Utility",
    "only pv": "Only PV",
    "n/a": "None",
}


def _resolve_power_watts(
    sensor_key: str,
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> float | None:
    """Resolve a power sensor and convert kW readings to W (case-insensitively)."""
    found = get_sensor_value_simple_entry(sensor_key, data, device_data)
    if not found:
        return None
    _, raw_val, unit = found
    value = safe_float(raw_val)
    if isinstance(unit, str) and unit.strip().lower() == "kw":
        value *= 1000.0
    return value


def _make_float_resolver(sensor_key: str, *, scale: float = 1.0) -> ResolverFn:
    def _resolver(
        data: Mapping[str, Any],
        device_data: Mapping[str, Any] | None = None,
    ) -> float:
        return safe_float(get_sensor_value_simple(sensor_key, data, device_data)) * scale

    _resolver.__name__ = f"resolve_{sensor_key}"
    return _resolver


def _make_raw_resolver(sensor_key: str) -> ResolverFn:
    def _resolver(
        data: Mapping[str, Any],
        device_data: Mapping[str, Any] | None = None,
    ) -> Any:
        return get_sensor_value_simple(sensor_key, data, device_data)

    _resolver.__name__ = f"resolve_{sensor_key}"
    return _resolver


def _make_power_watts_resolver(sensor_key: str) -> ResolverFn:
    def _resolver(
        data: Mapping[str, Any],
        device_data: Mapping[str, Any] | None = None,
    ) -> float | None:
        return _resolve_power_watts(sensor_key, data, device_data)

    _resolver.__name__ = f"resolve_{sensor_key}"
    return _resolver


def resolve_battery_charging_current(
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> float:
    raw = get_sensor_value_simple("battery_charging_current", data, device_data)
    return max(safe_float(raw), 0.0)


resolve_battery_charging_voltage = _make_float_resolver("battery_charging_voltage")


def resolve_battery_discharge_current(
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> float:
    """Return discharge current in Amps.

    For signed combined battery current fields (``bt_eybond_read_29`` /
    ``Battery Current``), negative values become positive discharge current
    and positive values return ``0.0``. Other fields are returned as-is.
    """
    found = get_sensor_value_simple_entry("battery_discharge_current", data, device_data)
    if not found:
        return 0.0

    key, raw_val, _ = found
    value = safe_float(raw_val)

    if str(key).strip().lower() in _SIGNED_BATTERY_CURRENT_KEYS:
        return abs(value) if value < 0 else 0.0
    return value


resolve_battery_voltage = _make_float_resolver("battery_voltage")


def resolve_battery_charging_power(
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> float:
    active_power = _resolve_power_watts("battery_active_power", data, device_data)
    if active_power is not None:
        return active_power if active_power > 0 else 0.0
    current = resolve_battery_charging_current(data, device_data)
    voltage = resolve_battery_charging_voltage(data, device_data) or resolve_battery_voltage(
        data, device_data
    )
    return current * voltage


def resolve_battery_discharge_power(
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> float:
    active_power = _resolve_power_watts("battery_active_power", data, device_data)
    if active_power is not None:
        return abs(active_power) if active_power < 0 else 0.0
    return resolve_battery_discharge_current(data, device_data) * resolve_battery_voltage(
        data, device_data
    )


def resolve_active_load_power(
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> float:
    """Resolve active load power in Watts, respecting explicit W/kW units."""
    found = get_sensor_value_simple_entry("active_load_power", data, device_data)
    if not found:
        return 0.0
    _, raw_val, unit = found
    value = safe_float(raw_val)
    if isinstance(unit, str):
        normalized_unit = unit.strip().lower()
        if normalized_unit == "kw":
            return value * 1000.0
        if normalized_unit == "w":
            return value
    return value * 1000.0


resolve_active_load_percentage = _make_float_resolver("active_load_percentage")


def resolve_output_priority(
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> Any:
    if not isinstance(data, Mapping):
        return None
    device_extra = data.get("device_extra")
    if not isinstance(device_extra, Mapping):
        return None
    return device_extra.get("output_priority")


def resolve_charge_priority(
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> str | None:
    raw = get_sensor_value_simple("charge_priority", data, device_data)
    if raw is None:
        return None
    raw_s = str(raw).strip()
    if raw_s in CHARGE_PRIORITY_NUMERIC_MAP:
        return CHARGE_PRIORITY_NUMERIC_MAP[raw_s]
    return CHARGE_PRIORITY_LABEL_MAP.get(raw_s.lower(), raw_s)


def resolve_grid_in_power(
    data: Mapping[str, Any],
    device_data: Mapping[str, Any] | None = None,
) -> float:
    """Resolve grid input power in Watts, scaling kW readings when needed."""
    power = _resolve_power_watts("grid_in_power", data, device_data)
    return power if power is not None else 0.0
resolve_battery_capacity = _make_float_resolver("battery_capacity")
resolve_grid_frequency = _make_raw_resolver("grid_frequency")
resolve_pv_power = _make_power_watts_resolver("pv_power")
resolve_pv2_power = _make_power_watts_resolver("pv2_power")
resolve_pv_voltage = _make_raw_resolver("pv_voltage")
resolve_pv2_voltage = _make_raw_resolver("pv2_voltage")
resolve_grid_input_voltage = _make_raw_resolver("grid_input_voltage")
resolve_grid_output_voltage = _make_raw_resolver("grid_output_voltage")
resolve_dc_module_temperature = _make_raw_resolver("dc_module_temperature")
resolve_inv_temperature = _make_raw_resolver("inv_temperature")

__all__ = [
    "CHARGE_PRIORITY_LABEL_MAP",
    "CHARGE_PRIORITY_NUMERIC_MAP",
    "resolve_active_load_percentage",
    "resolve_active_load_power",
    "resolve_battery_capacity",
    "resolve_battery_charging_current",
    "resolve_battery_charging_power",
    "resolve_battery_charging_voltage",
    "resolve_battery_discharge_current",
    "resolve_battery_discharge_power",
    "resolve_battery_voltage",
    "resolve_charge_priority",
    "resolve_dc_module_temperature",
    "resolve_grid_frequency",
    "resolve_grid_in_power",
    "resolve_grid_input_voltage",
    "resolve_grid_output_voltage",
    "resolve_inv_temperature",
    "resolve_output_priority",
    "resolve_pv2_power",
    "resolve_pv2_voltage",
    "resolve_pv_power",
    "resolve_pv_voltage",
]
