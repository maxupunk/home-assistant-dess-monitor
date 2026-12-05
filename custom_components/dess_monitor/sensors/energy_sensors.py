"""Cloud-polled energy integration sensors for DESS Monitor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorEntityDescription
from homeassistant.core import callback

from ..api.resolvers.data_resolvers import (
    resolve_active_load_power,
    resolve_battery_charging_power,
    resolve_battery_discharge_power,
    resolve_grid_in_power,
    resolve_pv2_power,
    resolve_pv_power,
)
from .base_energy import DessEnergySensorBase

if TYPE_CHECKING:
    from ..coordinators.coordinator import MainCoordinator
    from ..hub import InverterDevice

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class EnergySensorEntityDescription(SensorEntityDescription):
    """Describes a DESS Monitor cloud-polled energy integration sensor."""

    unique_suffix: str
    name_suffix: str
    power_fn: Callable[[dict[str, Any], dict[str, Any]], float | None]


class FunctionBasedEnergySensor(DessEnergySensorBase):
    """Energy sensor integrating power returned by a resolver function."""

    entity_description: EnergySensorEntityDescription

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: MainCoordinator,
        description: EnergySensorEntityDescription,
    ) -> None:
        """Initialize the function-based energy sensor."""
        super().__init__(inverter_device, coordinator)
        self.entity_description = description
        self._attr_unique_id = (
            f"{self._inverter_device.inverter_id}_{description.unique_suffix}"
        )
        self._attr_name = f"{self._inverter_device.name} {description.name_suffix}"

    @callback
    def _handle_coordinator_update(self) -> None:
        """Integrate the latest resolved power value and write state."""
        data = self.data
        if data is None:
            return
        try:
            current_value = self.entity_description.power_fn(
                data,
                self._inverter_device.device_data,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "Error resolving power for energy sensor %s: %s",
                self._attr_unique_id,
                err,
            )
            current_value = None

        self.update_energy_value(current_value)


ENERGY_SENSOR_DESCRIPTIONS: tuple[EnergySensorEntityDescription, ...] = (
    EnergySensorEntityDescription(
        key="pv_in_energy",
        unique_suffix="pv_in_energy",
        name_suffix="PV In Energy",
        power_fn=resolve_pv_power,
    ),
    EnergySensorEntityDescription(
        key="pv2_in_energy",
        unique_suffix="pv2_in_energy",
        name_suffix="PV2 In Energy",
        power_fn=resolve_pv2_power,
    ),
    EnergySensorEntityDescription(
        key="battery_in_energy",
        unique_suffix="battery_in_energy",
        name_suffix="Battery In Energy",
        power_fn=resolve_battery_charging_power,
    ),
    EnergySensorEntityDescription(
        key="battery_out_energy",
        unique_suffix="battery_out_energy",
        name_suffix="Battery Out Energy",
        power_fn=resolve_battery_discharge_power,
    ),
    EnergySensorEntityDescription(
        key="inverter_out_energy",
        unique_suffix="inverter_out_energy",
        name_suffix="Inverter Out Energy",
        power_fn=resolve_active_load_power,
    ),
    EnergySensorEntityDescription(
        key="inverter_in_energy",
        unique_suffix="inverter_in_energy",
        name_suffix="Inverter In Energy",
        power_fn=resolve_grid_in_power,
    ),
)


def create_energy_sensors(
    inverter_device: InverterDevice,
    coordinator: MainCoordinator,
) -> list[FunctionBasedEnergySensor]:
    """Create all cloud-polled energy integration sensors for an inverter."""
    return [
        FunctionBasedEnergySensor(inverter_device, coordinator, description)
        for description in ENERGY_SENSOR_DESCRIPTIONS
    ]


__all__ = [
    "ENERGY_SENSOR_DESCRIPTIONS",
    "EnergySensorEntityDescription",
    "FunctionBasedEnergySensor",
    "create_energy_sensors",
]
