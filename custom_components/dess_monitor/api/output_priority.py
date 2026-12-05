"""Domain helpers for inverter output priority normalization, option derivation, and I/O."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final

from custom_components.dess_monitor.api.query import find_ctrl_field_id, resolve_param
from custom_components.dess_monitor.api.resolvers.data_keys_map import SENSOR_KEYS_MAP

VALID_OUTPUT_PRIORITY_OPTIONS: Final[tuple[str, ...]] = (
    "Utility",
    "Solar",
    "SBU",
    "SUB",
    "SUF",
)

OUTPUT_PRIORITY_LABEL_MAP: Final[dict[str, str]] = {
    "UTILITY FIRST": "Utility",
    "UTILITY": "Utility",
    "UTI": "Utility",
    "SOLAR FIRST": "Solar",
    "SOLAR": "Solar",
    "SOL": "Solar",
    "SBU FIRST": "SBU",
    "SBU": "SBU",
    "SUB": "SUB",
    "SUF": "SUF",
}

OUTPUT_PRIORITY_DEVCODE_FALLBACKS: Final[dict[int, tuple[str, dict[str, str]]]] = {
    2341: (
        "los_output_source_priority",
        {
            "Utility": "0",
            "SUB": "0",
            "Solar": "1",
            "SBU": "2",
        },
    ),
    2428: (
        "bse_output_source_priority",
        {
            "Utility": "12336",
            "SUB": "12336",
            "Solar": "12337",
            "SBU": "12338",
        },
    ),
    2376: (
        "bse_eybond_ctrl_49",
        {
            "Utility": "0",
            "Solar": "1",
            "SBU": "2",
            "SUB": "3",
            "SUF": "4",
        },
    ),
}

_FALLBACK_PRIORITY_PARAM_NAME: Final[str] = "Output priority"
_FALLBACK_PRIORITY_PARAM_ID: Final[str] = "sy_eybond_read_49"


def normalize_output_priority_label(raw_label: Any) -> str | None:
    """Normalize upstream output priority labels and codes to HA option names."""
    if raw_label is None:
        return None
    cleaned = str(raw_label).strip().upper()
    if not cleaned:
        return None
    return OUTPUT_PRIORITY_LABEL_MAP.get(cleaned, cleaned)


def get_output_priority_items(ctrl_fields: Any) -> tuple[str | None, list[dict[str, Any]]]:
    """Return ``(param_id, items)`` for the output priority control field."""
    if not ctrl_fields:
        return None, []
    param_id = find_ctrl_field_id(
        ctrl_fields, SENSOR_KEYS_MAP.get("output_priority_option", ())
    )
    if not param_id:
        return None, []
    entry = resolve_param(ctrl_fields, {"id": param_id}, case_insensitive=True)
    if not isinstance(entry, Mapping):
        return param_id, []
    raw_items = entry.get("item")
    if not isinstance(raw_items, list):
        return param_id, []
    items = [item for item in raw_items if isinstance(item, dict)]
    return param_id, items


def derive_output_priority_options(
    ctrl_fields: Any,
    devcode: int | None = None,
) -> list[str]:
    """Derive selectable output priority options from ``ctrl_fields`` or ``devcode``."""
    _, items = get_output_priority_items(ctrl_fields)
    derived: list[str] = []
    for item in items:
        label = normalize_output_priority_label(item.get("val"))
        if label not in VALID_OUTPUT_PRIORITY_OPTIONS:
            continue
        if label not in derived:
            derived.append(label)

    if "Utility" in derived and "SUB" not in derived:
        derived.append("SUB")
    if derived:
        return derived

    options = ["Utility", "Solar", "SBU", "SUB"]
    if devcode == 2376 and "SUF" not in options:
        options.append("SUF")
    return options


def resolve_output_priority_fallback(
    pars: Any,
    ctrl_fields: Any = None,
) -> str | None:
    """Resolve output priority from ``last_data`` / ``pars`` when ctrl value is unavailable."""
    if not isinstance(pars, Mapping):
        return None

    groups_container = (
        pars["pars"] if isinstance(pars.get("pars"), Mapping) else pars
    )
    for group in groups_container.values():
        if not isinstance(group, list):
            continue
        for entry in group:
            if not isinstance(entry, Mapping):
                continue
            if (
                entry.get("par") != _FALLBACK_PRIORITY_PARAM_NAME
                and entry.get("id") != _FALLBACK_PRIORITY_PARAM_ID
            ):
                continue
            raw = entry.get("val")
            if raw is None:
                continue
            return normalize_output_priority_label(raw)
    return None


def _normalize_ctrl_key(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        numeric = float(text)
    except (ValueError, TypeError):
        return text
    if numeric.is_integer():
        return str(int(numeric))
    return text


def resolve_output_priority_write_target(
    device_data: Mapping[str, Any],
    value: str,
    ctrl_fields: Any = None,
) -> tuple[str, str] | None:
    """Resolve ``(param_id, wire_value)`` for setting inverter output priority."""
    if ctrl_fields is not None:
        param_id, items = get_output_priority_items(ctrl_fields)
        if param_id and items:
            wanted = normalize_output_priority_label(value)
            wanted_candidates = [wanted]
            if wanted == "SUB":
                has_sub = any(
                    normalize_output_priority_label(item.get("val")) == "SUB"
                    for item in items
                )
                if not has_sub:
                    wanted_candidates.append("Utility")
            for item in items:
                if normalize_output_priority_label(item.get("val")) not in wanted_candidates:
                    continue
                item_key = item.get("key")
                if item_key is None:
                    break
                return param_id, str(item_key)

    devcode = device_data.get("devcode") if isinstance(device_data, Mapping) else None
    if not isinstance(devcode, int):
        return None
    fallback = OUTPUT_PRIORITY_DEVCODE_FALLBACKS.get(devcode)
    if fallback is None:
        return None
    fallback_param_id, value_map = fallback
    param_value = value_map.get(value)
    if param_value is None:
        return None
    return fallback_param_id, param_value


async def set_inverter_output_priority(
    token: str,
    secret: str,
    device_data: Mapping[str, Any],
    value: str,
    ctrl_fields: Any = None,
    *,
    set_ctrl_fn: Callable[..., Awaitable[Any]] | None = None,
    session: Any = None,
) -> Any:
    """Set inverter output source priority using ``ctrl_fields`` or devcode fallback."""
    if set_ctrl_fn is None:
        try:
            from custom_components.dess_monitor.api import (
                set_ctrl_device_param as default_set_ctrl,
            )
        except ModuleNotFoundError as err:
            raise RuntimeError("aiohttp/homeassistant dependencies not available") from err
        set_ctrl_fn = default_set_ctrl

    target = resolve_output_priority_write_target(device_data, value, ctrl_fields)
    if target is None:
        return None

    param_id, param_value = target
    if session is not None:
        return await set_ctrl_fn(
            token, secret, device_data, param_id, param_value, session=session
        )
    return await set_ctrl_fn(token, secret, device_data, param_id, param_value)


async def get_inverter_output_priority(
    token: str,
    secret: str,
    ctrl_fields: Any,
    device_data: Mapping[str, Any],
    *,
    get_ctrl_fn: Callable[..., Awaitable[Any]] | None = None,
    session: Any = None,
) -> str | None:
    """Fetch and normalize current inverter output priority via ``queryDeviceCtrlValue``."""
    if get_ctrl_fn is None:
        try:
            from custom_components.dess_monitor.api import (
                get_device_ctrl_value as default_get_ctrl,
            )
        except ModuleNotFoundError as err:
            raise RuntimeError("aiohttp/homeassistant dependencies not available") from err
        get_ctrl_fn = default_get_ctrl

    param_id, items = get_output_priority_items(ctrl_fields)
    if param_id is None:
        return None

    item_key_to_val: dict[str, str] = {}
    for item in items:
        raw_key = item.get("key")
        raw_val = item.get("val")
        if raw_key is None or raw_val is None:
            continue
        item_key_to_val[str(raw_key).strip().upper()] = str(raw_val).strip().upper()

    if session is not None:
        result = await get_ctrl_fn(
            token, secret, device_data, param_id, session=session
        )
    else:
        result = await get_ctrl_fn(token, secret, device_data, param_id)

    raw = result.get("val") if isinstance(result, Mapping) else None
    if raw is None:
        return None

    normalized_key = _normalize_ctrl_key(raw)
    if normalized_key is None:
        return None
    raw_upper = normalized_key.strip().upper()
    code = item_key_to_val.get(raw_upper, raw_upper)
    normalized = normalize_output_priority_label(code)
    return normalized if normalized is not None else code


__all__ = [
    "OUTPUT_PRIORITY_DEVCODE_FALLBACKS",
    "OUTPUT_PRIORITY_LABEL_MAP",
    "VALID_OUTPUT_PRIORITY_OPTIONS",
    "derive_output_priority_options",
    "get_inverter_output_priority",
    "get_output_priority_items",
    "normalize_output_priority_label",
    "resolve_output_priority_fallback",
    "resolve_output_priority_write_target",
    "set_inverter_output_priority",
]
