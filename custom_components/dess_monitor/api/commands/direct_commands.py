"""Voltronic / PI30 direct hex command definitions and response decoders."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from enum import Enum
from typing import Any, Final


class BatteryType(Enum):
    AGM = "0"
    Flooded = "1"
    UserDefined = "2"
    LIB = "3"
    LIC = "4"
    RESERVED = "5"
    RESERVED_1 = "6"
    RESERVED_2 = "7"


class ACInputVoltageRange(Enum):
    Appliance = "0"
    UPS = "1"


class OutputSourcePriority(Enum):
    UtilityFirst = "0"
    SolarFirst = "1"
    SBU = "2"
    SUB = "3"
    BatteryOnly = "4"
    UtilityOnly = "5"
    SolarAndUtility = "6"
    Smart = "7"


class ChargerSourcePriority(Enum):
    UtilityFirst = "0"
    SolarFirst = "1"
    SolarAndUtility = "2"
    OnlySolar = "3"


class ParallelMode(Enum):
    Master = "0"
    Slave = "1"
    Standalone = "2"


class OperatingMode(Enum):
    PowerOn = "P"
    Standby = "S"
    Line = "L"
    Battery = "B"
    ShutdownApproaching = "D"
    Fault = "F"


QPIGS_FIELDS: Final[tuple[str, ...]] = (
    "grid_voltage",
    "grid_frequency",
    "ac_output_voltage",
    "ac_output_frequency",
    "output_apparent_power",
    "output_active_power",
    "load_percent",
    "bus_voltage",
    "battery_voltage",
    "battery_charging_current",
    "battery_capacity",
    "inverter_heat_sink_temperature",
    "pv_input_current",
    "pv_input_voltage",
    "scc_battery_voltage",
    "battery_discharge_current",
    "device_status_bits_b7_b0",
    "battery_voltage_offset",
    "eeprom_version",
    "pv_charging_power",
    "device_status_bits_b10_b8",
    "reserved_a",
    "reserved_bb",
    "reserved_cccc",
)

QPIGS2_FIELDS: Final[tuple[str, ...]] = (
    "pv_current",
    "pv_voltage",
    "pv_daily_energy",
)

QPIRI_FIELDS: Final[tuple[str, ...]] = (
    "rated_grid_voltage",
    "rated_input_current",
    "rated_ac_output_voltage",
    "rated_output_frequency",
    "rated_output_current",
    "rated_output_apparent_power",
    "rated_output_active_power",
    "rated_battery_voltage",
    "low_battery_to_ac_bypass_voltage",
    "shut_down_battery_voltage",
    "bulk_charging_voltage",
    "float_charging_voltage",
    "battery_type",
    "max_utility_charging_current",
    "max_charging_current",
    "ac_input_voltage_range",
    "output_source_priority",
    "charger_source_priority",
    "parallel_max_number",
    "reserved_uu",
    "reserved_v",
    "parallel_mode",
    "high_battery_voltage_to_battery_mode",
    "solar_work_condition_in_parallel",
    "solar_max_charging_power_auto_adjust",
    "rated_battery_capacity",
    "reserved_b",
    "reserved_ccc",
)

QPIRI_ENUM_TRANSFORMS: Final[dict[str, type[Enum]]] = {
    "battery_type": BatteryType,
    "ac_input_voltage_range": ACInputVoltageRange,
    "output_source_priority": OutputSourcePriority,
    "charger_source_priority": ChargerSourcePriority,
    "parallel_mode": ParallelMode,
}

QBEQI_FIELDS: Final[tuple[str, ...]] = (
    "equalization_function",
    "equalization_time",
    "interval_days",
    "max_charging_current",
    "float_voltage",
    "reserved_1",
    "equalization_timeout",
    "immediate_activation_flag",
    "elapsed_time",
)

DIRECT_COMMANDS: Final[dict[str, str]] = {
    "QPIGS": "51 50 49 47 53 B7 A9 0D",
    "QPIGS2": "51 50 49 47 53 32 2B 8A 0D",
    "QPIRI": "51 50 49 52 49 F8 54 0D",
    "QMOD": "51 4D 4F 44 49 C1 0D",
    "QPIWS": "51 50 49 57 53 B4 DA 0D",
    "QVFW": "51 56 46 57 62 99 0D",
    "QMCHGCR": "51 4D 43 48 47 43 52 D8 55 0D",
    "QMUCHGCR": "51 4D 55 43 48 47 43 52 26 34 0D",
    "QFLAG": "51 46 4C 41 47 98 74 0D",
    "QSID": "51 53 49 44 BB 05 0D",
    "QID": "51 49 44 D6 EA 0D",
    "QMN": "51 4D 4E BB 64 0D",
    "QBEQI": "51 42 45 51 49 31 6B 0D",
}

# Backward-compatible module attribute name.
direct_commands = DIRECT_COMMANDS

_PI30_RESERVED_CRC_BYTES: Final[frozenset[int]] = frozenset({0x0A, 0x0D, 0x28})


def _calculate_pi30_crc16(data: bytes) -> bytes:
    """Calculate Voltronic PI30 CRC16-XMODEM with reserved-byte adjustment."""
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    hi = (crc >> 8) & 0xFF
    lo = crc & 0xFF
    if hi in _PI30_RESERVED_CRC_BYTES:
        hi += 1
    if lo in _PI30_RESERVED_CRC_BYTES:
        lo += 1
    return bytes((hi, lo))


def decode_ascii_response(hex_string: str) -> str:
    """Decode a space-separated hex response into a stripped ASCII payload.

    If a valid trailing PI30 CRC16 + CR (``0x0D``) frame trailer is present,
    the 2 CRC bytes and CR are stripped before ASCII decoding so printable
    CRC bytes cannot corrupt the final field.
    """
    if not isinstance(hex_string, str) or not hex_string.strip():
        raise ValueError("Empty or non-string hex response")

    hex_values = hex_string.strip().split()
    try:
        byte_values = bytes(int(part, 16) for part in hex_values)
    except ValueError as err:
        raise ValueError(f"Malformed hex byte sequence: {err}") from err

    if byte_values.endswith(b"\r") and len(byte_values) >= 4:
        payload = byte_values[:-3]
        trailer_crc = byte_values[-3:-1]
        if _calculate_pi30_crc16(payload) == trailer_crc:
            byte_values = payload

    ascii_str = byte_values.decode("ascii", errors="ignore").strip()
    if ascii_str.startswith("("):
        ascii_str = ascii_str[1:]
    return ascii_str


def _decode_positional_fields(
    ascii_str: str,
    fields: Sequence[str],
    enum_transforms: Mapping[str, type[Enum]] | None = None,
) -> dict[str, Any]:
    values = ascii_str.split()
    if not enum_transforms:
        return dict(zip(fields, values))

    result: dict[str, Any] = {}
    for field, value in zip(fields, values):
        enum_cls = enum_transforms.get(field)
        if enum_cls is not None:
            try:
                result[field] = enum_cls(value).name
            except ValueError:
                result[field] = value
        else:
            result[field] = value
    return result


def decode_qpigs(ascii_str: str) -> dict[str, Any]:
    return _decode_positional_fields(ascii_str, QPIGS_FIELDS)


def decode_qpigs2(ascii_str: str) -> dict[str, Any]:
    return _decode_positional_fields(ascii_str, QPIGS2_FIELDS)


def decode_qpiri(ascii_str: str) -> dict[str, Any]:
    return _decode_positional_fields(ascii_str, QPIRI_FIELDS, QPIRI_ENUM_TRANSFORMS)


def decode_qmod(ascii_str: str) -> dict[str, Any]:
    stripped = ascii_str.strip()
    if not stripped:
        return {"operating_mode": "Unknown"}
    mode_code = stripped[0]
    try:
        mode: OperatingMode | str = OperatingMode(mode_code)
    except ValueError:
        mode = "Unknown"
    return {"operating_mode": mode}


def decode_qmn(ascii_str: str) -> dict[str, str]:
    return {"Model": ascii_str.strip()}


def decode_qid(ascii_str: str) -> dict[str, str]:
    return {"Device ID": ascii_str.strip()}


def decode_qflag(ascii_str: str) -> dict[str, str]:
    return {"Enabled/Disabled Flags": ascii_str.strip()}


def decode_qvfw(ascii_str: str) -> dict[str, str]:
    return {"Firmware Version": ascii_str.replace("VERFW:", "").strip()}


def decode_qbeqi(ascii_str: str) -> dict[str, Any]:
    return _decode_positional_fields(ascii_str, QBEQI_FIELDS)


COMMAND_DECODERS: Final[dict[str, Callable[[str], dict[str, Any]]]] = {
    "QPIGS": decode_qpigs,
    "QPIGS2": decode_qpigs2,
    "QPIRI": decode_qpiri,
    "QMOD": decode_qmod,
    "QMN": decode_qmn,
    "QID": decode_qid,
    "QSID": decode_qid,
    "QFLAG": decode_qflag,
    "QVFW": decode_qvfw,
    "QBEQI": decode_qbeqi,
}


def decode_direct_response(command: str, hex_input: str | None) -> dict[str, Any]:
    """Decode a hex response for ``command`` using the registered decoder."""
    if not hex_input or (
        isinstance(hex_input, str) and hex_input.strip().lower() == "null"
    ):
        return {"error": "null response received. Command not accepted."}

    try:
        ascii_str = decode_ascii_response(hex_input)
    except ValueError as err:
        return {"error": f"Invalid hex response: {err}"}

    if "NAK" in ascii_str:
        return {"error": "NAK response received. Command not accepted."}

    decoder = COMMAND_DECODERS.get(command.upper())
    if decoder is not None:
        return decoder(ascii_str)
    return {"Raw": ascii_str}


def get_command_hex(command_name: str) -> str:
    """Return the hex command string for ``command_name`` or raise ``ValueError``."""
    if not isinstance(command_name, str) or not command_name.strip():
        raise ValueError(f"Unknown direct command: {command_name!r}")
    normalized = command_name.strip().upper()
    hex_cmd = DIRECT_COMMANDS.get(normalized)
    if hex_cmd is None:
        raise ValueError(f"Unknown direct command: {command_name!r}")
    return hex_cmd


def get_command_name_by_hex(hex_string: str) -> str | None:
    """Resolve a command name from its space-separated hex representation."""
    if not isinstance(hex_string, str) or not hex_string.strip():
        return None
    normalized_input = " ".join(hex_string.split()).upper()
    for name, hex_cmd in DIRECT_COMMANDS.items():
        if normalized_input == hex_cmd.upper():
            return name
    return None


__all__ = [
    "ACInputVoltageRange",
    "BatteryType",
    "COMMAND_DECODERS",
    "ChargerSourcePriority",
    "DIRECT_COMMANDS",
    "OperatingMode",
    "OutputSourcePriority",
    "ParallelMode",
    "QBEQI_FIELDS",
    "QPIGS2_FIELDS",
    "QPIGS_FIELDS",
    "QPIRI_ENUM_TRANSFORMS",
    "QPIRI_FIELDS",
    "decode_ascii_response",
    "decode_direct_response",
    "decode_qbeqi",
    "decode_qflag",
    "decode_qid",
    "decode_qmn",
    "decode_qmod",
    "decode_qpigs",
    "decode_qpigs2",
    "decode_qpiri",
    "decode_qvfw",
    "direct_commands",
    "get_command_hex",
    "get_command_name_by_hex",
]
