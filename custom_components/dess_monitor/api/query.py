"""Pure-Python query and numeric conversion utilities for nested DESS API payloads."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def _dict_matches_condition(
    item: Mapping[str, Any],
    condition: Mapping[str, Any],
    *,
    case_insensitive: bool,
) -> bool:
    for key, expected in condition.items():
        if key not in item:
            return False
        actual = item[key]
        if case_insensitive and isinstance(actual, str) and isinstance(expected, str):
            if actual.lower() != expected.lower():
                return False
        elif actual != expected:
            return False
    return True


def resolve_param(
    data: Any,
    where: Mapping[str, Any] | list[Mapping[str, Any]],
    case_insensitive: bool = False,
    find_all: bool = False,
    default: Any = None,
    root_keys: Iterable[str] | None = None,
) -> Any:
    """Recursively search nested dicts/lists for dicts matching ``where``.

    Args:
        data: Nested structure (dict, list, etc.).
        where: Dict of AND conditions or list of dicts (OR of AND conditions).
        case_insensitive: Compare strings case-insensitively when True.
        find_all: Return all matching dicts when True; otherwise first match.
        default: Value returned when no match is found.
        root_keys: Optional top-level keys of ``data`` to restrict search to.
    """
    if isinstance(where, Mapping):
        conditions: list[Mapping[str, Any]] = [where]
    elif isinstance(where, list):
        conditions = [cond for cond in where if isinstance(cond, Mapping)]
    else:
        return default

    if not conditions:
        return default

    found: list[dict[str, Any]] = []

    def _matches(item: Mapping[str, Any]) -> bool:
        return any(
            _dict_matches_condition(item, cond, case_insensitive=case_insensitive)
            for cond in conditions
        )

    def _search(current: Any) -> bool:
        if isinstance(current, dict):
            if _matches(current):
                found.append(current)
                if not find_all:
                    return True
            for value in current.values():
                if isinstance(value, (dict, list)):
                    if _search(value) and not find_all:
                        return True
        elif isinstance(current, list):
            for element in current:
                if isinstance(element, (dict, list)):
                    if _search(element) and not find_all:
                        return True
        return False

    if root_keys is not None and isinstance(data, dict):
        for key in root_keys:
            if key in data:
                if _search(data[key]) and not find_all:
                    break
    else:
        _search(data)

    if find_all:
        return found if found else default
    return found[0] if found else default


def safe_float(val: Any, default: float = 0.0) -> float:
    """Safely convert a value to float, returning ``default`` on None or parse error."""
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def find_ctrl_field_id(ctrl_fields: Any, candidate_keys: Iterable[str]) -> str | None:
    """Find the control field ``id`` matching any candidate key by id, name, or par."""
    if not ctrl_fields:
        return None
    for key in candidate_keys:
        for field_name in ("id", "name", "par"):
            res = resolve_param(ctrl_fields, {field_name: key}, case_insensitive=True)
            if isinstance(res, dict) and res.get("id"):
                return str(res["id"])
    return None


__all__ = [
    "find_ctrl_field_id",
    "resolve_param",
    "safe_float",
]
