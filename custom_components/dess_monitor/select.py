"""Platform for DESS Monitor select integration."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api.helpers import resolve_ctrl_field_id
from .api.output_priority import derive_output_priority_options
from .api.resolvers.data_resolvers import resolve_output_priority
from .const import CONF_DYNAMIC_SETTINGS, DEFAULT_MAIN_SCAN_INTERVAL
from .entity import DessMonitorEntity, DynamicSettingEntityBase
from .util import resolve_number_with_unit

if TYPE_CHECKING:
    from . import HubConfigEntry
    from .coordinators.coordinator import MainCoordinator
    from .hub import InverterDevice

_LOGGER = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(seconds=DEFAULT_MAIN_SCAN_INTERVAL)
PARALLEL_UPDATES = 1


def _is_output_priority_field(
    field_data: dict[str, Any],
    output_priority_field_id: str | None,
) -> bool:
    """Return True if ctrl_field is already exposed via InverterOutputPrioritySelect."""
    field_id = str(field_data.get("id", "")).strip().lower()
    if output_priority_field_id and field_id == output_priority_field_id.lower():
        return True
    if field_id == "bse_eybond_ctrl_49":
        return True
    field_name = str(field_data.get("name", "")).strip().lower()
    return "output priority" in field_name or "output source priority" in field_name


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: HubConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add select entities for passed config_entry in Home Assistant."""
    hub = config_entry.runtime_data
    coordinator = hub.coordinator
    coordinator_data = coordinator.data if isinstance(coordinator.data, dict) else {}
    enable_dynamic_settings = (
        config_entry.options.get(CONF_DYNAMIC_SETTINGS, False) is True
    )

    new_entities: list[SelectEntity] = []
    for item in hub.items:
        new_entities.append(InverterOutputPrioritySelect(item, coordinator))

        device_payload = coordinator_data.get(item.inverter_id)
        if not isinstance(device_payload, dict):
            continue

        fields = device_payload.get("ctrl_fields")
        if not isinstance(fields, list):
            continue

        if enable_dynamic_settings:
            _LOGGER.debug(
                "Setting up dynamic select settings for %s",
                item.inverter_id,
            )
            output_priority_field_id = resolve_ctrl_field_id(
                fields, "output_priority_option"
            )
            new_entities.extend(
                InverterDynamicSettingSelect(item, coordinator, field_data)
                for field_data in fields
                if isinstance(field_data, dict)
                and "item" in field_data
                and not _is_output_priority_field(field_data, output_priority_field_id)
            )

    if new_entities:
        async_add_entities(new_entities)


class InverterOutputPrioritySelect(DessMonitorEntity, SelectEntity):
    """Select entity for inverter output source priority."""

    _attr_current_option: str | None = None

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: MainCoordinator,
    ) -> None:
        """Initialize the output priority select entity."""
        super().__init__(inverter_device, coordinator)
        self._attr_unique_id = f"{self._inverter_device.inverter_id}_output_priority"
        self._attr_name = f"{self._inverter_device.name} Output Priority"
        self._sync_from_coordinator_data()

    def _sync_from_coordinator_data(self) -> None:
        """Synchronize available options and current selection from coordinator data."""
        data = self.data
        device_data = self._inverter_device.device_data or {}
        devcode = device_data.get("devcode")
        ctrl_fields = data.get("ctrl_fields") if isinstance(data, dict) else None

        self._attr_options = derive_output_priority_options(
            ctrl_fields,
            devcode=devcode,
        )

        if data is not None:
            try:
                self._attr_current_option = resolve_output_priority(data, device_data)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug(
                    "Error resolving output priority for %s: %s",
                    self._inverter_device.inverter_id,
                    err,
                )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._sync_from_coordinator_data()
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Change inverter output priority via the coordinator."""
        if option not in self.options:
            return

        data = self.data
        ctrl_fields = data.get("ctrl_fields") if isinstance(data, dict) else None

        try:
            result = await self.coordinator.async_set_output_priority(
                self._inverter_device.device_data,
                option,
                ctrl_fields=ctrl_fields,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Failed to set output priority to %s for %s: %s",
                option,
                self._inverter_device.name,
                err,
            )
            return

        if result is None:
            return

        self._attr_current_option = option
        self.async_write_ha_state()
        await self.coordinator.async_request_refresh()


def _format_dynamic_select_value(
    raw_value: Any,
    has_unit: bool,
) -> str:
    """Format a dynamic select option/value consistently."""
    if not has_unit:
        return str(raw_value)
    return str(resolve_number_with_unit(raw_value))


class InverterDynamicSettingSelect(DynamicSettingEntityBase, SelectEntity):
    """Dynamic enumerated inverter setting controlled via DESS Monitor API."""

    _attr_current_option: str | None = None

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: MainCoordinator,
        field_data: dict[str, Any],
    ) -> None:
        """Initialize the dynamic setting select entity."""
        super().__init__(inverter_device, coordinator, field_data)
        has_unit = "unit" in field_data
        items = field_data.get("item") or []
        self._attr_options = [
            _format_dynamic_select_value(entry["val"], has_unit)
            for entry in items
        ]
        self._attr_options_keys: list[str] = [str(entry["key"]) for entry in items]

    def _match_option(self, raw_value: Any) -> str | None:
        """Match an API value against option labels or option keys."""
        if raw_value is None:
            return None
        has_unit = "unit" in self._field_data
        formatted_val = _format_dynamic_select_value(raw_value, has_unit).strip().lower()
        lowered_options = [opt.strip().lower() for opt in self._attr_options]
        if formatted_val in lowered_options:
            return self._attr_options[lowered_options.index(formatted_val)]

        raw_key = str(raw_value).strip().lower()
        lowered_keys = [key.strip().lower() for key in self._attr_options_keys]
        if raw_key in lowered_keys:
            return self._attr_options[lowered_keys.index(raw_key)]
        return None

    async def async_update(self, force: bool = False) -> None:
        """Refresh the active option from the API respecting cache TTL.

        Write-only or unreadable fields remain available with current_option=None
        so they can still be controlled from Home Assistant.
        """
        now = self._now()
        if self._is_cache_valid(now, force=force):
            return

        response = await self._async_fetch_ctrl_value()
        if not isinstance(response, dict):
            return

        if response.get("err", 0) == 0:
            self._attr_current_option = self._match_option(response.get("val"))
        else:
            self._attr_current_option = None

        self._last_updated = now
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Send selected option key to the inverter."""
        if option not in self._attr_options:
            return

        param_value = self._attr_options_keys[self._attr_options.index(option)]
        if not await self._async_write_ctrl_value(param_value):
            return

        self._attr_current_option = option
        self._last_updated = self._now()
        self.async_write_ha_state()
