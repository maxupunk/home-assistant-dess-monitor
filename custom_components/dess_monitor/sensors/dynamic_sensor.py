"""Dynamic raw diagnostic sensors discovered from API parameter payloads."""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfFrequency,
    UnitOfPower,
)
from homeassistant.core import callback

from .init_sensors import SensorBase

if TYPE_CHECKING:
    from ..coordinators.coordinator import MainCoordinator
    from ..hub import InverterDevice


class DessSensorSource(Enum):
    """Payload source for dynamically discovered raw sensors."""

    PARS_ES = "pars"
    SP_LAST_DATA = "last_data"
    ENERGY_FLOW = "energy_flow"


DYNAMIC_UNIT_MAP: dict[str, tuple[SensorDeviceClass, str]] = {
    "kW": (SensorDeviceClass.POWER, UnitOfPower.KILO_WATT),
    "W": (SensorDeviceClass.POWER, UnitOfPower.WATT),
    "A": (SensorDeviceClass.CURRENT, UnitOfElectricCurrent.AMPERE),
    "V": (SensorDeviceClass.VOLTAGE, UnitOfElectricPotential.VOLT),
    "HZ": (SensorDeviceClass.FREQUENCY, UnitOfFrequency.HERTZ),
    "%": (SensorDeviceClass.BATTERY, PERCENTAGE),
}


def _safe_parse_float(value: Any) -> float | None:
    """Safely parse raw dynamic sensor value as float."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_from_pars_es(data: dict[str, Any], par_id: str) -> Any:
    """Extract raw value from PARS_ES coordinator payload."""
    pars = data.get("pars")
    if not isinstance(pars, dict):
        return "0"
    parameters = pars.get("parameter")
    if not isinstance(parameters, list):
        return "0"
    for item in parameters:
        if isinstance(item, dict) and item.get("par") == par_id:
            return item.get("val", "0")
    return "0"


def _extract_from_sp_last_data(data: dict[str, Any], par_id: str) -> Any:
    """Extract raw value from SP_LAST_DATA coordinator payload."""
    last_data = data.get("last_data")
    if not isinstance(last_data, dict):
        return "0"
    pars = last_data.get("pars")
    if not isinstance(pars, dict):
        return "0"
    prefix = f"{par_id.split('_', 1)[0]}_"
    group = pars.get(prefix)
    if not isinstance(group, list):
        return "0"
    for item in group:
        if isinstance(item, dict) and item.get("id") == par_id:
            return item.get("val", "0")
    return "0"


_SOURCE_EXTRACTORS: dict[DessSensorSource, Callable[[dict[str, Any], str], Any]] = {
    DessSensorSource.PARS_ES: _extract_from_pars_es,
    DessSensorSource.SP_LAST_DATA: _extract_from_sp_last_data,
}


class InverterDynamicSensor(SensorBase):
    """Diagnostic sensor dynamically created from raw DESS API parameter entries."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: MainCoordinator,
        sensor_data: dict[str, Any],
        sensor_source: DessSensorSource,
    ) -> None:
        """Initialize the dynamic sensor."""
        super().__init__(inverter_device, coordinator)
        self._sensor_par_id: str = str(sensor_data["par"])
        self._sensor_source = sensor_source
        # Include sensor source in unique_id to avoid duplicates between PARS_ES and SP_LAST_DATA
        self._attr_unique_id = (
            f"{self._inverter_device.inverter_id}_raw_"
            f"{sensor_source.value}_{self._sensor_par_id}"
        )
        self._attr_name = f"{self._inverter_device.name} Raw {sensor_data['name']}"

        device_class, display_unit = DYNAMIC_UNIT_MAP[sensor_data["unit"]]
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = display_unit
        self._attr_native_value = _safe_parse_float(sensor_data.get("val"))

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        data = self.data
        if data is None:
            return
        extractor = _SOURCE_EXTRACTORS.get(self._sensor_source)
        if extractor is not None:
            raw_val = extractor(data, self._sensor_par_id)
            self._attr_native_value = _safe_parse_float(raw_val)
        self.async_write_ha_state()


def _is_valid_parameter(param: Any) -> bool:
    """Return True if a raw API parameter dict has a supported unit."""
    return (
        isinstance(param, dict)
        and "unit" in param
        and param["unit"] in DYNAMIC_UNIT_MAP
    )


def create_dynamic_sensors(
    inverter_device: InverterDevice,
    coordinator: MainCoordinator,
) -> list[InverterDynamicSensor]:
    """Build dynamic raw diagnostic sensors from coordinator payload."""
    coordinator_data = coordinator.data
    if not isinstance(coordinator_data, dict):
        return []
    data = coordinator_data.get(inverter_device.inverter_id)
    if not isinstance(data, dict):
        return []

    sensors: list[InverterDynamicSensor] = []

    pars_section = data.get("pars")
    if isinstance(pars_section, dict):
        for parameter in pars_section.get("parameter") or []:
            if _is_valid_parameter(parameter) and "par" in parameter and "name" in parameter:
                sensors.append(
                    InverterDynamicSensor(
                        inverter_device,
                        coordinator,
                        parameter,
                        DessSensorSource.PARS_ES,
                    )
                )

    last_data_section = data.get("last_data")
    if isinstance(last_data_section, dict):
        last_pars = last_data_section.get("pars")
        if isinstance(last_pars, dict):
            for params in last_pars.values():
                if not isinstance(params, list):
                    continue
                for parameter in params:
                    if (
                        _is_valid_parameter(parameter)
                        and "id" in parameter
                        and "par" in parameter
                    ):
                        sensors.append(
                            InverterDynamicSensor(
                                inverter_device,
                                coordinator,
                                {
                                    "par": parameter["id"],
                                    "name": parameter["par"],
                                    "val": parameter.get("val"),
                                    "unit": parameter["unit"],
                                },
                                DessSensorSource.SP_LAST_DATA,
                            )
                        )

    return sensors


__all__ = [
    "DYNAMIC_UNIT_MAP",
    "DessSensorSource",
    "InverterDynamicSensor",
    "create_dynamic_sensors",
]
