"""Platform for DESS Monitor sensor integration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import CONF_DIRECT_REQUEST_PROTOCOL, CONF_RAW_SENSORS
from .sensors.direct_energy_sensors import create_direct_energy_sensors
from .sensors.direct_sensor import create_direct_sensors, generate_qpiri_sensors
from .sensors.dynamic_sensor import create_dynamic_sensors
from .sensors.energy_sensors import create_energy_sensors
from .sensors.init_sensors import create_init_sensors

if TYPE_CHECKING:
    from . import HubConfigEntry
    from .coordinators.coordinator import MainCoordinator
    from .hub import Hub, InverterDevice


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: HubConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add sensors for passed config_entry in Home Assistant."""
    hub = config_entry.runtime_data
    new_devices: list[SensorEntity] = []

    for item in hub.items:
        new_devices.extend(create_static_sensors(item, hub.coordinator))

        if should_add_dynamic_sensors(config_entry, hub, item):
            new_devices.extend(create_dynamic_sensors(item, hub.coordinator))

        if should_add_direct_sensors(config_entry, hub, item):
            new_devices.extend(create_direct_sensors(item, hub.direct_coordinator))
            new_devices.extend(generate_qpiri_sensors(item, hub.direct_coordinator))
            new_devices.extend(
                create_direct_energy_sensors(item, hub.direct_coordinator, hass)
            )

    if new_devices:
        async_add_entities(new_devices)


def create_static_sensors(
    item: InverterDevice,
    coordinator: MainCoordinator,
) -> list[SensorEntity]:
    """Return static value-resolving and energy sensors for an inverter."""
    sensors: list[SensorEntity] = []
    sensors.extend(create_init_sensors(item, coordinator))
    sensors.extend(create_energy_sensors(item, coordinator))
    return sensors


def should_add_dynamic_sensors(
    config_entry: HubConfigEntry,
    hub: Hub,
    item: InverterDevice,
) -> bool:
    """Return True if raw diagnostic dynamic sensors should be registered."""
    return (
        bool(config_entry.options.get(CONF_RAW_SENSORS, False))
        and isinstance(hub.coordinator.data, dict)
        and item.inverter_id in hub.coordinator.data
    )


def should_add_direct_sensors(
    config_entry: HubConfigEntry,
    hub: Hub,
    item: InverterDevice,
) -> bool:
    """Return True if direct-protocol sensors should be registered."""
    return (
        bool(config_entry.options.get(CONF_DIRECT_REQUEST_PROTOCOL, False))
        and hub.direct_coordinator is not None
        and isinstance(hub.direct_coordinator.data, dict)
        and item.inverter_id in hub.direct_coordinator.data
    )
