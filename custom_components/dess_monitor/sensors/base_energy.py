"""Shared base class for trapezoidal-integration energy sensors."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfEnergy

from ..entity import DessMonitorEntity
from .energy_integrator import TrapezoidalEnergyIntegrator

if TYPE_CHECKING:
    from ..hub import InverterDevice


class DessEnergySensorBase(RestoreSensor, DessMonitorEntity):
    """Base sensor that restores and integrates power (W) into energy (Wh)."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = UnitOfEnergy.WATT_HOUR
    _attr_suggested_display_precision = 0

    def __init__(self, inverter_device: InverterDevice, coordinator: Any) -> None:
        """Initialize the energy integration sensor."""
        super().__init__(inverter_device, coordinator)
        self._integrator = TrapezoidalEnergyIntegrator()
        self._attr_native_value: float = 0.0
        self._is_restored = False

    async def async_added_to_hass(self) -> None:
        """Restore persisted energy value from Home Assistant storage."""
        restored_value: Any = None
        if (last_sensor_data := await self.async_get_last_extra_data()) is not None:
            restored_value = last_sensor_data.as_dict().get("native_value")

        self._attr_native_value = self._integrator.restore(restored_value)
        self._is_restored = True
        await super().async_added_to_hass()

    @property
    def available(self) -> bool:
        """Return True only when the device is available and state has been restored."""
        return super().available and self._is_restored

    def update_energy_value(
        self,
        current_power: float | None,
        *,
        write_state: bool = True,
    ) -> None:
        """Integrate the latest power sample and optionally write HA state."""
        self._attr_native_value = self._integrator.add_sample(current_power)
        if write_state:
            self.async_write_ha_state()
