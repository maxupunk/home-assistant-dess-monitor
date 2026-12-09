"""Static value-resolving sensors for DESS Monitor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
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
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import callback

from ..api.resolvers.data_resolvers import (
    resolve_active_load_percentage,
    resolve_active_load_power,
    resolve_battery_capacity,
    resolve_battery_charging_current,
    resolve_battery_charging_power,
    resolve_battery_discharge_current,
    resolve_battery_discharge_power,
    resolve_battery_voltage,
    resolve_charge_priority,
    resolve_dc_module_temperature,
    resolve_grid_frequency,
    resolve_grid_in_power,
    resolve_grid_input_voltage,
    resolve_grid_output_voltage,
    resolve_inv_temperature,
    resolve_output_priority,
    resolve_pv2_power,
    resolve_pv2_voltage,
    resolve_pv_power,
    resolve_pv_voltage,
)
from ..entity import DessMonitorEntity

if TYPE_CHECKING:
    from ..coordinators.coordinator import MainCoordinator
    from ..hub import InverterDevice

_LOGGER = logging.getLogger(__name__)

INVERTER_STATUS_OPTIONS: tuple[str, ...] = (
    "NORMAL",
    "OFFLINE",
    "FAULT",
    "STANDBY",
    "WARNING",
)
OUTPUT_PRIORITY_OPTIONS: tuple[str, ...] = (
    "Utility",
    "Solar",
    "SBU",
    "SUB",
    "SUF",
)
CHARGE_PRIORITY_OPTIONS: tuple[str, ...] = (
    "Utility First",
    "PV First",
    "PV Is At The Same Level As Utility",
    "Only PV",
    "None",
)


def _resolve_pv_total_energy(
    data: dict[str, Any],
    _device_data: dict[str, Any],
) -> Any:
    """Safely extract total PV energy from device metadata."""
    device = data.get("device")
    if not isinstance(device, dict):
        return None
    return device.get("energyTotal")


def _resolve_inverter_status(
    data: dict[str, Any],
    _device_data: dict[str, Any],
) -> str | None:
    """Safely map numeric inverter status code to enum option string."""
    device = data.get("device")
    if not isinstance(device, dict):
        return None
    status = device.get("status")
    if isinstance(status, int) and 0 <= status < len(INVERTER_STATUS_OPTIONS):
        return INVERTER_STATUS_OPTIONS[status]
    return None


@dataclass(frozen=True, kw_only=True)
class DessSensorEntityDescription(SensorEntityDescription):
    """Describes a DESS Monitor static value-resolving sensor."""

    name_suffix: str
    unique_suffix: str
    value_fn: Callable[[dict[str, Any], dict[str, Any]], Any]
    # Number of consecutive zero/None readings required before a previously
    # valid non-zero value is replaced. The DESS cloud occasionally returns
    # partial payloads where a field is missing and the resolver yields 0.0
    # (e.g. battery SoC/voltage dropping to 0 for a single poll). 0 disables.
    zero_glitch_confirmations: int = 0


class SensorBase(DessMonitorEntity, SensorEntity):
    """Base sensor class for DESS Monitor coordinator-backed sensors."""


class ValueResolvingSensor(SensorBase):
    """Sensor whose state is computed by a resolver description."""

    entity_description: DessSensorEntityDescription

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: MainCoordinator,
        description: DessSensorEntityDescription,
    ) -> None:
        """Initialize the sensor from its description."""
        super().__init__(inverter_device, coordinator)
        self.entity_description = description
        self._attr_name = f"{inverter_device.name} {description.name_suffix}"
        self._attr_unique_id = (
            f"{inverter_device.inverter_id}_{description.unique_suffix}"
        )
        if description.options is not None:
            self._attr_options = list(description.options)
        self._zero_streak = 0
        self._update_native_value()

    def _filter_zero_glitch(self, value: Any) -> Any:
        """Hold the last valid value while a zero/None reading is unconfirmed."""
        required = self.entity_description.zero_glitch_confirmations
        if required <= 0:
            return value

        is_zero = value is None or (
            isinstance(value, (int, float)) and not isinstance(value, bool) and value == 0
        )
        if not is_zero:
            self._zero_streak = 0
            return value

        previous = self._attr_native_value
        has_previous = (
            isinstance(previous, (int, float))
            and not isinstance(previous, bool)
            and previous != 0
        )
        if not has_previous:
            return value

        self._zero_streak += 1
        if self._zero_streak >= required:
            return value

        _LOGGER.debug(
            "Ignoring transient zero for %s (%d/%d), keeping %s",
            self._attr_unique_id,
            self._zero_streak,
            required,
            previous,
        )
        return previous

    def _update_native_value(self) -> None:
        """Resolve and assign native_value safely from current coordinator data."""
        data = self.data
        if data is None:
            return
        try:
            value = self.entity_description.value_fn(
                data,
                self._inverter_device.device_data,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "Error resolving sensor %s: %s",
                self._attr_unique_id,
                err,
            )
            value = None

        value = self._filter_zero_glitch(value)

        if (
            self.entity_description.device_class == SensorDeviceClass.ENUM
            and isinstance(value, str)
            and self._attr_options is not None
            and value not in self._attr_options
        ):
            self._attr_options = [*self._attr_options, value]

        self._attr_native_value = value

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._update_native_value()
        self.async_write_ha_state()


STATIC_SENSOR_DESCRIPTIONS: tuple[DessSensorEntityDescription, ...] = (
    # Grid sensors
    DessSensorEntityDescription(
        key="grid_in_voltage",
        name_suffix="Grid In Voltage",
        unique_suffix="grid_in_voltage",
        value_fn=resolve_grid_input_voltage,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=0,
    ),
    DessSensorEntityDescription(
        key="grid_in_frequency",
        name_suffix="Grid In Frequency",
        unique_suffix="grid_in_frequency",
        value_fn=resolve_grid_frequency,
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    DessSensorEntityDescription(
        key="grid_in_power",
        name_suffix="Grid In Power",
        unique_suffix="grid_in_power",
        value_fn=resolve_grid_in_power,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    # PV sensors
    DessSensorEntityDescription(
        key="pv_power",
        name_suffix="PV Power",
        unique_suffix="pv_power",
        value_fn=resolve_pv_power,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DessSensorEntityDescription(
        key="pv2_power",
        name_suffix="PV2 Power",
        unique_suffix="pv2_power",
        value_fn=resolve_pv2_power,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DessSensorEntityDescription(
        key="pv_total_energy",
        name_suffix="PV Total Energy",
        unique_suffix="pv_total_energy",
        value_fn=_resolve_pv_total_energy,
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        state_class=SensorStateClass.TOTAL,
    ),
    DessSensorEntityDescription(
        key="pv_voltage",
        name_suffix="PV Voltage",
        unique_suffix="pv_voltage",
        value_fn=resolve_pv_voltage,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=0,
    ),
    DessSensorEntityDescription(
        key="pv2_voltage",
        name_suffix="PV2 Voltage",
        unique_suffix="pv2_voltage",
        value_fn=resolve_pv2_voltage,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=0,
    ),
    # Battery sensors
    DessSensorEntityDescription(
        key="battery",
        name_suffix="Battery Voltage",
        unique_suffix="battery",
        value_fn=resolve_battery_voltage,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
        zero_glitch_confirmations=3,
    ),
    DessSensorEntityDescription(
        key="battery_charge_current",
        name_suffix="Battery Charge Current",
        unique_suffix="battery_charge_current",
        value_fn=resolve_battery_charging_current,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=1,
    ),
    DessSensorEntityDescription(
        key="battery_charge_power",
        name_suffix="Battery Charge Power",
        unique_suffix="battery_charge_power",
        value_fn=resolve_battery_charging_power,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DessSensorEntityDescription(
        key="battery_discharge_current",
        name_suffix="Battery Discharge Current",
        unique_suffix="battery_discharge_current",
        value_fn=resolve_battery_discharge_current,
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=1,
    ),
    DessSensorEntityDescription(
        key="battery_discharge_power",
        name_suffix="Battery Discharge Power",
        unique_suffix="battery_discharge_power",
        value_fn=resolve_battery_discharge_power,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DessSensorEntityDescription(
        key="battery_capacity",
        name_suffix="Battery Capacity",
        unique_suffix="battery_capacity",
        value_fn=resolve_battery_capacity,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        zero_glitch_confirmations=3,
    ),
    # Inverter sensors
    DessSensorEntityDescription(
        key="status",
        name_suffix="Status",
        unique_suffix="status",
        value_fn=_resolve_inverter_status,
        device_class=SensorDeviceClass.ENUM,
        options=list(INVERTER_STATUS_OPTIONS),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    DessSensorEntityDescription(
        key="output_priority",
        name_suffix="Output Priority",
        unique_suffix="output_priority",
        value_fn=resolve_output_priority,
        device_class=SensorDeviceClass.ENUM,
        options=list(OUTPUT_PRIORITY_OPTIONS),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    DessSensorEntityDescription(
        key="inverter_out_voltage",
        name_suffix="Inverter Out Voltage",
        unique_suffix="inverter_out_voltage",
        value_fn=resolve_grid_output_voltage,
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=0,
    ),
    DessSensorEntityDescription(
        key="inverter_out_power",
        name_suffix="Inverter Out Power",
        unique_suffix="inverter_out_power",
        value_fn=resolve_active_load_power,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
    ),
    DessSensorEntityDescription(
        key="inverter_dc_temperature",
        name_suffix="Inverter DC Temperature",
        unique_suffix="inverter_dc_temperature",
        value_fn=resolve_dc_module_temperature,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    DessSensorEntityDescription(
        key="inverter_inv_temperature",
        name_suffix="Inverter INV Temperature",
        unique_suffix="inverter_inv_temperature",
        value_fn=resolve_inv_temperature,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    DessSensorEntityDescription(
        key="inverter_load",
        name_suffix="Inverter Load",
        unique_suffix="inverter_load",
        value_fn=resolve_active_load_percentage,
        device_class=SensorDeviceClass.POWER_FACTOR,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
    ),
    # Inverter config sensors
    DessSensorEntityDescription(
        key="charge_priority",
        name_suffix="Charge Priority",
        unique_suffix="charge_priority",
        value_fn=resolve_charge_priority,
        device_class=SensorDeviceClass.ENUM,
        options=list(CHARGE_PRIORITY_OPTIONS),
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


def create_init_sensors(
    inverter_device: InverterDevice,
    coordinator: MainCoordinator,
) -> list[ValueResolvingSensor]:
    """Create all static value-resolving sensors for an inverter device."""
    return [
        ValueResolvingSensor(inverter_device, coordinator, description)
        for description in STATIC_SENSOR_DESCRIPTIONS
    ]


__all__ = [
    "CHARGE_PRIORITY_OPTIONS",
    "INVERTER_STATUS_OPTIONS",
    "OUTPUT_PRIORITY_OPTIONS",
    "STATIC_SENSOR_DESCRIPTIONS",
    "DessSensorEntityDescription",
    "SensorBase",
    "ValueResolvingSensor",
    "create_init_sensors",
]
