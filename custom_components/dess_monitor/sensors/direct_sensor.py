"""Direct protocol (QPIGS/QPIGS2/QPIRI) sensors for DESS Monitor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import callback

from ..api.commands.direct_commands import (
    ACInputVoltageRange,
    BatteryType,
    ChargerSourcePriority,
    OutputSourcePriority,
    ParallelMode,
)
from ..entity import DessMonitorEntity

if TYPE_CHECKING:
    from ..coordinators.direct_coordinator import DirectCoordinator
    from ..hub import InverterDevice

_LOGGER = logging.getLogger(__name__)


def _compute_direct_pv2_power(data: dict[str, Any]) -> float | None:
    """Calculate PV2 power (W) from qpigs2 current and voltage."""
    qpigs2 = data.get("qpigs2")
    if not isinstance(qpigs2, dict):
        return None
    try:
        return float(qpigs2["pv_current"]) * float(qpigs2["pv_voltage"])
    except (KeyError, ValueError, TypeError):
        return None


@dataclass(frozen=True, kw_only=True)
class DirectSensorEntityDescription(SensorEntityDescription):
    """Describes a direct-protocol sensor entity."""

    data_section: str = ""
    data_key: str = ""
    sensor_suffix: str = ""
    name_suffix: str = ""
    value_fn: Callable[[dict[str, Any]], Any] | None = None
    enum_class: type[Enum] | None = None


class DirectSensorBase(DessMonitorEntity, SensorEntity):
    """Base sensor class for direct-protocol sensors."""


class DirectSensor(DirectSensorBase):
    """Data-driven sensor for direct protocol payloads (QPIGS/QPIGS2/QPIRI)."""

    entity_description: DirectSensorEntityDescription

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: DirectCoordinator,
        description: DirectSensorEntityDescription,
    ) -> None:
        """Initialize the direct sensor from its description."""
        super().__init__(inverter_device, coordinator)
        self.entity_description = description

        suffix = description.sensor_suffix or description.data_key
        name_part = description.name_suffix or description.data_key.replace("_", " ").title()

        self._attr_unique_id = f"{self._inverter_device.inverter_id}_direct_{suffix}"
        self._attr_name = f"{self._inverter_device.name} Direct {name_part}"

        if description.enum_class is not None:
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = [member.name for member in description.enum_class]

        self._update_native_value()

    def _extract_value(self, data: dict[str, Any]) -> Any:
        """Extract and coerce sensor value from direct coordinator payload."""
        desc = self.entity_description
        if desc.value_fn is not None:
            return desc.value_fn(data)

        section = data.get(desc.data_section)
        if not isinstance(section, dict):
            return None

        raw_value = section.get(desc.data_key)
        if raw_value is None:
            return None

        if desc.enum_class is not None:
            enum_val = raw_value.name if isinstance(raw_value, Enum) else str(raw_value)
            if self._attr_options is not None and enum_val not in self._attr_options:
                self._attr_options = [*self._attr_options, enum_val]
            return enum_val

        try:
            return float(raw_value)
        except (ValueError, TypeError):
            return None

    def _update_native_value(self) -> None:
        """Update native_value safely from current coordinator data."""
        data = self.data
        if data is None:
            return
        try:
            self._attr_native_value = self._extract_value(data)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "Error resolving direct sensor %s: %s",
                self._attr_unique_id,
                err,
            )
            self._attr_native_value = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the direct coordinator."""
        self._update_native_value()
        self.async_write_ha_state()


def _qpiri_voltage(
    data_key: str,
    name_suffix: str,
    entity_category: EntityCategory | None = None,
) -> DirectSensorEntityDescription:
    return DirectSensorEntityDescription(
        key=f"qpiri_{data_key}",
        data_section="qpiri",
        data_key=data_key,
        name_suffix=name_suffix,
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
        entity_category=entity_category,
    )


def _qpiri_current(
    data_key: str,
    name_suffix: str,
    entity_category: EntityCategory | None = None,
) -> DirectSensorEntityDescription:
    return DirectSensorEntityDescription(
        key=f"qpiri_{data_key}",
        data_section="qpiri",
        data_key=data_key,
        name_suffix=name_suffix,
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=0,
        entity_category=entity_category,
    )


def _qpiri_enum(
    data_key: str,
    name_suffix: str,
    enum_class: type[Enum],
    entity_category: EntityCategory | None = None,
) -> DirectSensorEntityDescription:
    return DirectSensorEntityDescription(
        key=f"qpiri_{data_key}",
        data_section="qpiri",
        data_key=data_key,
        name_suffix=name_suffix,
        device_class=SensorDeviceClass.ENUM,
        enum_class=enum_class,
        entity_category=entity_category,
    )


def _qpiri_diagnostic(
    data_key: str,
    name_suffix: str,
) -> DirectSensorEntityDescription:
    return DirectSensorEntityDescription(
        key=f"qpiri_{data_key}",
        data_section="qpiri",
        data_key=data_key,
        name_suffix=name_suffix,
        entity_category=EntityCategory.DIAGNOSTIC,
    )


DIRECT_SENSOR_DESCRIPTIONS: tuple[DirectSensorEntityDescription, ...] = (
    DirectSensorEntityDescription(
        key="pv_power",
        data_section="qpigs",
        data_key="pv_charging_power",
        sensor_suffix="pv_power",
        name_suffix="PV Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="pv2_power",
        sensor_suffix="pv2_power",
        name_suffix="PV2 Power",
        value_fn=_compute_direct_pv2_power,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="pv_voltage",
        data_section="qpigs",
        data_key="pv_input_voltage",
        sensor_suffix="pv_voltage",
        name_suffix="PV Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    ),
    DirectSensorEntityDescription(
        key="pv2_voltage",
        data_section="qpigs2",
        data_key="pv_voltage",
        sensor_suffix="pv2_voltage",
        name_suffix="PV2 Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    ),
    DirectSensorEntityDescription(
        key="pv_input_current",
        data_section="qpigs",
        data_key="pv_input_current",
        sensor_suffix="pv_input_current",
        name_suffix="PV Input Current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="pv2_current",
        data_section="qpigs2",
        data_key="pv_current",
        sensor_suffix="pv2_current",
        name_suffix="PV2 Current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="battery",
        data_section="qpigs",
        data_key="battery_voltage",
        sensor_suffix="battery",
        name_suffix="Battery Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    ),
    DirectSensorEntityDescription(
        key="battery_charging_current",
        data_section="qpigs",
        data_key="battery_charging_current",
        sensor_suffix="battery_charging_current",
        name_suffix="Battery Charging Current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="battery_discharge_current",
        data_section="qpigs",
        data_key="battery_discharge_current",
        sensor_suffix="battery_discharge_current",
        name_suffix="Battery Discharge Current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="battery_capacity",
        data_section="qpigs",
        data_key="battery_capacity",
        sensor_suffix="battery_capacity",
        name_suffix="Battery Capacity",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="inverter_out_power",
        data_section="qpigs",
        data_key="output_active_power",
        sensor_suffix="inverter_out_power",
        name_suffix="Inverter Out Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="inverter_temperature",
        data_section="qpigs",
        data_key="inverter_heat_sink_temperature",
        sensor_suffix="inverter_temperature",
        name_suffix="Inverter Temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="grid_voltage",
        data_section="qpigs",
        data_key="grid_voltage",
        sensor_suffix="grid_voltage",
        name_suffix="Grid Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    ),
    DirectSensorEntityDescription(
        key="grid_freq",
        data_section="qpigs",
        data_key="grid_frequency",
        sensor_suffix="grid_freq",
        name_suffix="Grid Frequency",
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        suggested_display_precision=1,
    ),
    DirectSensorEntityDescription(
        key="ac_output_voltage",
        data_section="qpigs",
        data_key="ac_output_voltage",
        sensor_suffix="ac_output_voltage",
        name_suffix="AC Output Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    ),
    DirectSensorEntityDescription(
        key="ac_output_freq",
        data_section="qpigs",
        data_key="ac_output_frequency",
        sensor_suffix="ac_output_freq",
        name_suffix="AC Output Frequency",
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        suggested_display_precision=1,
    ),
    # Preserve W / POWER for backward compatibility with existing HA history
    DirectSensorEntityDescription(
        key="output_apparent_power",
        data_section="qpigs",
        data_key="output_apparent_power",
        sensor_suffix="output_apparent_power",
        name_suffix="Apparent Power",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="load_percent",
        data_section="qpigs",
        data_key="load_percent",
        sensor_suffix="load_percent",
        name_suffix="Load Percent",
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
    ),
    DirectSensorEntityDescription(
        key="bus_voltage",
        data_section="qpigs",
        data_key="bus_voltage",
        sensor_suffix="bus_voltage",
        name_suffix="Bus Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    ),
    DirectSensorEntityDescription(
        key="scc_batt_voltage",
        data_section="qpigs",
        data_key="scc_battery_voltage",
        sensor_suffix="scc_batt_voltage",
        name_suffix="SCC Battery Voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
    ),
)


QPIRI_SENSOR_DESCRIPTIONS: tuple[DirectSensorEntityDescription, ...] = (
    _qpiri_voltage("rated_grid_voltage", "Rated Grid Voltage", EntityCategory.DIAGNOSTIC),
    _qpiri_current("rated_input_current", "Rated Input Current", EntityCategory.DIAGNOSTIC),
    _qpiri_voltage("rated_ac_output_voltage", "Rated AC Output Voltage", EntityCategory.DIAGNOSTIC),
    DirectSensorEntityDescription(
        key="qpiri_rated_output_frequency",
        data_section="qpiri",
        data_key="rated_output_frequency",
        name_suffix="Rated Output Frequency",
        device_class=SensorDeviceClass.FREQUENCY,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    _qpiri_current("rated_output_current", "Rated Output Current", EntityCategory.DIAGNOSTIC),
    DirectSensorEntityDescription(
        key="qpiri_rated_output_apparent_power",
        data_section="qpiri",
        data_key="rated_output_apparent_power",
        name_suffix="Rated Output Apparent Power",
        device_class=SensorDeviceClass.APPARENT_POWER,
        native_unit_of_measurement=UnitOfApparentPower.VOLT_AMPERE,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    DirectSensorEntityDescription(
        key="qpiri_rated_output_active_power",
        data_section="qpiri",
        data_key="rated_output_active_power",
        name_suffix="Rated Output Active Power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    _qpiri_voltage("rated_battery_voltage", "Rated Battery Voltage", EntityCategory.DIAGNOSTIC),
    _qpiri_voltage("low_battery_to_ac_bypass_voltage", "Low Battery to AC Bypass Voltage"),
    _qpiri_voltage("shut_down_battery_voltage", "Shut Down Battery Voltage"),
    _qpiri_voltage("bulk_charging_voltage", "Bulk Charging Voltage"),
    _qpiri_voltage("float_charging_voltage", "Float Charging Voltage"),
    _qpiri_enum("battery_type", "Battery Type", BatteryType, EntityCategory.DIAGNOSTIC),
    _qpiri_current("max_utility_charging_current", "Max Utility Charging Current"),
    _qpiri_current("max_charging_current", "Max Charging Current"),
    _qpiri_enum("ac_input_voltage_range", "AC Input Voltage Range", ACInputVoltageRange),
    _qpiri_enum("output_source_priority", "Output Source Priority", OutputSourcePriority),
    _qpiri_enum("charger_source_priority", "Charger Source Priority", ChargerSourcePriority),
    _qpiri_diagnostic("parallel_max_number", "Parallel Max Number"),
    _qpiri_diagnostic("reserved_uu", "Reserved UU"),
    _qpiri_diagnostic("reserved_v", "Reserved V"),
    _qpiri_enum("parallel_mode", "Parallel Mode", ParallelMode, EntityCategory.DIAGNOSTIC),
    _qpiri_voltage("high_battery_voltage_to_battery_mode", "High Battery Voltage to Battery Mode"),
    _qpiri_diagnostic("solar_work_condition_in_parallel", "Solar Work Condition In Parallel"),
    _qpiri_diagnostic("solar_max_charging_power_auto_adjust", "Solar Max Charging Power Auto Adjust"),
    DirectSensorEntityDescription(
        key="qpiri_rated_battery_capacity",
        data_section="qpiri",
        data_key="rated_battery_capacity",
        name_suffix="Rated Battery Capacity",
        native_unit_of_measurement="Ah",
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    _qpiri_diagnostic("reserved_b", "Reserved B"),
    _qpiri_diagnostic("reserved_ccc", "Reserved CCC"),
)


def create_direct_sensors(
    inverter_device: InverterDevice,
    coordinator: DirectCoordinator,
) -> list[DirectSensor]:
    """Create all QPIGS/QPIGS2 direct-protocol sensors for an inverter."""
    return [
        DirectSensor(inverter_device, coordinator, description)
        for description in DIRECT_SENSOR_DESCRIPTIONS
    ]


def generate_qpiri_sensors(
    inverter_device: InverterDevice,
    coordinator: DirectCoordinator,
) -> list[DirectSensor]:
    """Create all QPIRI configuration/rating direct sensors for an inverter."""
    return [
        DirectSensor(inverter_device, coordinator, description)
        for description in QPIRI_SENSOR_DESCRIPTIONS
    ]


__all__ = [
    "DIRECT_SENSOR_DESCRIPTIONS",
    "QPIRI_SENSOR_DESCRIPTIONS",
    "DirectSensor",
    "DirectSensorBase",
    "DirectSensorEntityDescription",
    "create_direct_sensors",
    "generate_qpiri_sensors",
]
