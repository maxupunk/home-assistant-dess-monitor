"""Utility helpers for the DESS Monitor integration."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .const import DEVICE_STATUS_OFFLINE

# Matches a leading numeric value optionally followed by whitespace/unit text,
# while rejecting date/time/version-like tokens such as "2025-01-01", "12:30", "1.2.3".
_NUMBER_WITH_UNIT_RE = re.compile(
    r"^\s*([-+]?\d+(?:\.\d+)?)(?:\s*$|(?:\s+|[^\d.\-+:/]).*)$"
)


def resolve_number_with_unit(val: Any) -> float | Any:
    """Extract a leading float from a numeric-with-unit string, or return val unchanged."""
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return float(val)
    if not isinstance(val, str):
        return val

    match = _NUMBER_WITH_UNIT_RE.match(val)
    if match is None:
        return val

    try:
        return float(match.group(1))
    except (ValueError, TypeError):
        return val


def filter_active_devices(
    devices: Iterable[dict[str, Any]],
    selected_ids: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Return online devices, optionally restricted to selected PN or UID values."""
    active_devices = [
        device
        for device in devices
        if isinstance(device, dict) and device.get("status") != DEVICE_STATUS_OFFLINE
    ]
    if not selected_ids:
        return active_devices

    selected_set = {str(device_id) for device_id in selected_ids}
    return [
        device
        for device in active_devices
        if str(device.get("pn")) in selected_set
        or str(device.get("uid")) in selected_set
    ]
