"""Platform for DESS Monitor number integration."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DEFAULT_MAIN_SCAN_INTERVAL
from .entity import DynamicSettingEntityBase, build_device_info
from .util import resolve_number_with_unit

if TYPE_CHECKING:
    from . import HubConfigEntry
    from .coordinators.coordinator import MainCoordinator
    from .hub import InverterDevice

SCAN_INTERVAL = timedelta(seconds=DEFAULT_MAIN_SCAN_INTERVAL)
PARALLEL_UPDATES = 1


def format_ctrl_number(value: float) -> str:
    """Format a numeric control value for the DESS ``ctrlDevice`` API.

    Some fields (e.g. the SoC percentage settings) reject a decimal payload such
    as ``"90.0"`` with ``ERR_FAIL(Write Data Beyond The Acceptable Range)`` even
    though ``"90"`` is accepted, so integral values are sent without decimals.
    """
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:g}"


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: HubConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add number entities for passed config_entry in Home Assistant."""
    hub = config_entry.runtime_data
    coordinator = hub.coordinator
    coordinator_data = coordinator.data if isinstance(coordinator.data, dict) else {}

    new_entities: list[NumberEntity] = []
    for item in hub.items:
        device_payload = coordinator_data.get(item.inverter_id)
        if isinstance(device_payload, dict):
            fields = device_payload.get("ctrl_fields")
            if isinstance(fields, list):
                new_entities.extend(
                    InverterDynamicSettingNumber(item, coordinator, field_data)
                    for field_data in fields
                    if isinstance(field_data, dict) and "item" not in field_data
                )

        new_entities.append(BatteryCapacityNumber(item))

    if new_entities:
        async_add_entities(new_entities)


class InverterDynamicSettingNumber(DynamicSettingEntityBase, NumberEntity):
    """Dynamic numeric inverter setting controlled via DESS Monitor API."""

    _attr_native_value: float | None = None

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: MainCoordinator,
        field_data: dict[str, Any],
    ) -> None:
        """Initialize the dynamic setting number entity."""
        super().__init__(inverter_device, coordinator, field_data)
        raw_unit = field_data.get("unit")
        cleaned_unit = raw_unit.strip() if isinstance(raw_unit, str) else None
        self._attr_native_unit_of_measurement = cleaned_unit or None
        self._attr_native_min_value = 0.0
        self._attr_native_max_value = 100.0
        self._attr_native_step = 0.1
        self._attr_mode = NumberMode.BOX

    async def async_update(self) -> None:
        """Refresh the numeric parameter from the API respecting cache TTL."""
        now = self._now()
        if self._is_cache_valid(now):
            return

        response = await self._async_fetch_ctrl_value()
        if not isinstance(response, dict) or response.get("err", 0) != 0:
            return

        raw_val = response.get("val")
        parsed = resolve_number_with_unit(raw_val) if raw_val is not None else None
        if isinstance(parsed, (int, float)) and not isinstance(parsed, bool):
            self._attr_native_value = float(parsed)
        else:
            self._attr_native_value = None
        self._last_updated = now
        self.async_write_ha_state()

    async def async_set_native_value(self, value: float) -> None:
        """Send updated numeric value to the inverter."""
        if not await self._async_write_ctrl_value(format_ctrl_number(value)):
            return

        self._attr_native_value = float(value)
        self._last_updated = self._now()
        self.async_write_ha_state()


class BatteryCapacityNumber(NumberEntity, RestoreEntity):
    """User-configured battery capacity (Wh) used by virtual SoC calculation."""

    def __init__(self, inverter_device: InverterDevice) -> None:
        """Initialize the virtual SoC battery capacity number entity."""
        self._inverter_device = inverter_device
        self._attr_unique_id = f"{inverter_device.inverter_id}_battery_capacity_wh"
        self._attr_name = f"{inverter_device.name} vSoC Battery Capacity"
        self._attr_native_value: float | None = None
        self._attr_native_min_value = 0.0
        self._attr_native_max_value = 100000.0
        self._attr_native_step = 10.0
        self._attr_mode = NumberMode.BOX
        self._attr_native_unit_of_measurement = "Wh"
        self._attr_icon = "mdi:battery"
        self._attr_device_info = build_device_info(inverter_device)

    async def async_added_to_hass(self) -> None:
        """Restore previously configured battery capacity from HA state."""
        await super().async_added_to_hass()
        state = await self.async_get_last_state()
        if state is not None and state.state not in ("unknown", "unavailable"):
            try:
                self._attr_native_value = float(state.state)
            except (ValueError, TypeError):
                self._attr_native_value = None

    async def async_set_native_value(self, value: float) -> None:
        """Update configured battery capacity."""
        self._attr_native_value = float(value)
        self.async_write_ha_state()
