"""Direct protocol energy integration and virtual SoC sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import slugify

from ..const import DOMAIN
from ..entity import DessMonitorEntity
from .base_energy import DessEnergySensorBase
from .energy_integrator import VirtualSocCalculator

if TYPE_CHECKING:
    from ..coordinators.direct_coordinator import DirectCoordinator
    from ..hub import InverterDevice

_LOGGER = logging.getLogger(__name__)


def _extract_section_float(
    data: dict[str, Any],
    section_name: str,
    key: str,
) -> float | None:
    """Safely extract a float from a direct coordinator payload section."""
    section = data.get(section_name)
    if not isinstance(section, dict):
        return None
    raw = section.get(key)
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _direct_pv_power(data: dict[str, Any]) -> float | None:
    return _extract_section_float(data, "qpigs", "pv_charging_power")


def _direct_pv2_power(data: dict[str, Any]) -> float | None:
    current = _extract_section_float(data, "qpigs2", "pv_current")
    voltage = _extract_section_float(data, "qpigs2", "pv_voltage")
    if current is None or voltage is None:
        return None
    return current * voltage


def _direct_inverter_output_power(data: dict[str, Any]) -> float | None:
    return _extract_section_float(data, "qpigs", "output_active_power")


def _direct_battery_in_power(data: dict[str, Any]) -> float | None:
    """Compute battery charging power; return 0.0 when idle to prevent stale-power integration."""
    current = _extract_section_float(data, "qpigs", "battery_charging_current")
    voltage = _extract_section_float(data, "qpiri", "bulk_charging_voltage")
    if current is None or voltage is None:
        return None
    return current * voltage if current > 0.0 else 0.0


def _direct_battery_out_power(data: dict[str, Any]) -> float | None:
    """Compute battery discharging power; return 0.0 when idle to prevent stale-power integration."""
    current = _extract_section_float(data, "qpigs", "battery_discharge_current")
    voltage = _extract_section_float(data, "qpigs", "battery_voltage")
    if current is None or voltage is None:
        return None
    return current * voltage if current > 0.0 else 0.0


@dataclass(frozen=True, kw_only=True)
class DirectEnergySensorDescription(SensorEntityDescription):
    """Describes a direct-protocol energy integration sensor."""

    sensor_suffix: str
    name_suffix: str
    power_fn: Callable[[dict[str, Any]], float | None]


class DirectEnergySensor(DessEnergySensorBase):
    """Energy sensor integrating power computed from direct protocol payloads."""

    entity_description: DirectEnergySensorDescription

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: DirectCoordinator,
        description: DirectEnergySensorDescription,
    ) -> None:
        """Initialize the direct energy integration sensor."""
        super().__init__(inverter_device, coordinator)
        self.entity_description = description
        self._attr_unique_id = (
            f"{self._inverter_device.inverter_id}_direct_{description.sensor_suffix}"
        )
        self._attr_name = f"{self._inverter_device.name} Direct {description.name_suffix}"

    @callback
    def _handle_coordinator_update(self) -> None:
        """Compute power sample and integrate into energy total."""
        data = self.data
        if data is None:
            return
        try:
            power = self.entity_description.power_fn(data)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "Error resolving direct energy power for %s: %s",
                self._attr_unique_id,
                err,
            )
            power = None

        self.update_energy_value(power)


# Preserve exact legacy suffixes (including historical double `_direct_direct_` prefixes)
DIRECT_ENERGY_SENSOR_DESCRIPTIONS: tuple[DirectEnergySensorDescription, ...] = (
    DirectEnergySensorDescription(
        key="direct_pv_power_energy",
        sensor_suffix="direct_pv_power_energy",
        name_suffix="PV Power Energy",
        power_fn=_direct_pv_power,
    ),
    DirectEnergySensorDescription(
        key="direct_pv2_power_energy",
        sensor_suffix="direct_pv2_power_energy",
        name_suffix="PV2 Power Energy",
        power_fn=_direct_pv2_power,
    ),
    DirectEnergySensorDescription(
        key="direct_inverter_out_power_energy",
        sensor_suffix="direct_inverter_out_power_energy",
        name_suffix="Inverter Out Power Energy",
        power_fn=_direct_inverter_output_power,
    ),
    DirectEnergySensorDescription(
        key="battery_in_power_energy",
        sensor_suffix="battery_in_power_energy",
        name_suffix="Battery In Energy",
        power_fn=_direct_battery_in_power,
    ),
    DirectEnergySensorDescription(
        key="battery_out_power_energy",
        sensor_suffix="battery_out_power_energy",
        name_suffix="Battery Out Energy",
        power_fn=_direct_battery_out_power,
    ),
)


class DirectBatteryStateOfChargeSensor(RestoreSensor, DessMonitorEntity):
    """Virtual battery State of Charge (%) sensor driven by direct-protocol metrics."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: DirectCoordinator,
        hass: HomeAssistant | None = None,
    ) -> None:
        """Initialize the virtual SoC sensor without registering listeners prematurely."""
        super().__init__(inverter_device, coordinator)
        self._attr_unique_id = (
            f"{self._inverter_device.inverter_id}_direct_battery_state_of_charge"
        )
        self._attr_name = f"{self._inverter_device.name} Direct Battery State of Charge"
        self._calculator = VirtualSocCalculator()
        self._restored = False
        self._capacity_entity_id: str | None = None
        self._initial_hass = hass

    def _resolve_capacity_entity_id(self) -> str:
        """Resolve companion battery capacity number entity via registry, with slug fallback."""
        hass = self.hass or self._initial_hass
        capacity_unique_id = f"{self._inverter_device.inverter_id}_battery_capacity_wh"
        if hass is not None:
            try:
                registry = er.async_get(hass)
                entity_id = registry.async_get_entity_id(
                    "number",
                    DOMAIN,
                    capacity_unique_id,
                )
                if entity_id:
                    return entity_id
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Entity registry lookup failed for %s: %s", capacity_unique_id, err)

        device_slug = slugify(self._inverter_device.name)
        return f"number.{device_slug}_vsoc_battery_capacity"

    async def async_added_to_hass(self) -> None:
        """Restore persisted SoC state and attach lifecycle-managed capacity listener."""
        self._capacity_entity_id = self._resolve_capacity_entity_id()

        hass = self.hass or self._initial_hass
        if hass is not None:
            state = hass.states.get(self._capacity_entity_id)
            self._apply_capacity_state(state, write_state=False)

        restored_val: Any = None
        if (last_data := await self.async_get_last_extra_data()) is not None:
            restored_val = last_data.as_dict().get("native_value")

        self._attr_native_value = self._calculator.restore_soc(restored_val)
        self._restored = True

        if hass is not None:
            self.async_on_remove(
                async_track_state_change_event(
                    hass,
                    [self._capacity_entity_id],
                    self._handle_battery_capacity_change,
                )
            )

        await super().async_added_to_hass()

    def _get_qpiri_voltage(self, key: str) -> float | None:
        """Return a positive voltage value from the qpiri payload section, or None."""
        data = self.data
        if data is None:
            return None
        voltage = _extract_section_float(data, "qpiri", key)
        if voltage is not None and voltage > 0.0:
            return voltage
        return None

    @property
    def available(self) -> bool:
        """Return True when restored, capacity is configured, and bulk voltage is known."""
        return (
            super().available
            and self._restored
            and self._calculator.has_valid_capacity
            and self._get_qpiri_voltage("bulk_charging_voltage") is not None
        )

    @callback
    def _handle_battery_capacity_change(self, event: Event) -> None:
        """Handle updates to the companion battery capacity number entity."""
        state = event.data.get("new_state")
        self._apply_capacity_state(state, write_state=True)

    def _apply_capacity_state(
        self,
        state: State | None,
        *,
        write_state: bool,
    ) -> None:
        """Parse battery capacity from HA state object and update calculator."""
        raw_state = state.state if state is not None else None
        if raw_state in (None, "unknown", "unavailable"):
            capacity = self._calculator.set_capacity(None)
        else:
            capacity = self._calculator.set_capacity(raw_state)

        if capacity is None:
            self._attr_native_value = None

        if write_state:
            self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Update virtual SoC from direct coordinator battery telemetry."""
        data = self.data
        if data is None:
            return

        current_voltage = _extract_section_float(data, "qpigs", "battery_voltage")
        charging_current = _extract_section_float(data, "qpigs", "battery_charging_current") or 0.0
        discharging_current = _extract_section_float(data, "qpigs", "battery_discharge_current") or 0.0

        if current_voltage is None:
            self._attr_native_value = None
            self.async_write_ha_state()
            return

        power = VirtualSocCalculator.compute_battery_power(
            charging_current=charging_current,
            discharging_current=discharging_current,
            voltage=current_voltage,
        )
        bulk_voltage = self._get_qpiri_voltage("bulk_charging_voltage")
        floating_voltage = self._get_qpiri_voltage("float_charging_voltage")

        self._attr_native_value = self._calculator.update(
            current_power_w=power,
            current_voltage=current_voltage,
            bulk_voltage=bulk_voltage,
            floating_voltage=floating_voltage,
        )
        self.async_write_ha_state()


def create_direct_energy_sensors(
    inverter_device: InverterDevice,
    coordinator: DirectCoordinator,
    hass: HomeAssistant | None = None,
) -> list[SensorEntity]:
    """Create all direct-protocol energy integration sensors and virtual SoC sensor."""
    sensors: list[SensorEntity] = [
        DirectEnergySensor(inverter_device, coordinator, description)
        for description in DIRECT_ENERGY_SENSOR_DESCRIPTIONS
    ]
    sensors.append(DirectBatteryStateOfChargeSensor(inverter_device, coordinator, hass))
    return sensors


__all__ = [
    "DIRECT_ENERGY_SENSOR_DESCRIPTIONS",
    "DirectBatteryStateOfChargeSensor",
    "DirectEnergySensor",
    "DirectEnergySensorDescription",
    "create_direct_energy_sensors",
]
