"""Shared base entities and device info helpers for DESS Monitor."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, DYNAMIC_SETTING_CACHE_TTL

if TYPE_CHECKING:
    from .hub import InverterDevice

_LOGGER = logging.getLogger(__name__)


def _as_optional_str(value: Any) -> str | None:
    """Convert a device registry metadata field to str | None for HA 2026+."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def build_device_info(inverter_device: InverterDevice) -> DeviceInfo:
    """Build Home Assistant DeviceInfo for an InverterDevice."""
    device_data = inverter_device.device_data or {}
    return DeviceInfo(
        identifiers={(DOMAIN, str(inverter_device.inverter_id))},
        name=_as_optional_str(inverter_device.name),
        sw_version=_as_optional_str(inverter_device.firmware_version),
        model=_as_optional_str(device_data.get("pn")),
        serial_number=_as_optional_str(device_data.get("sn")),
        hw_version=_as_optional_str(device_data.get("devcode")),
        model_id=_as_optional_str(device_data.get("devaddr")),
        manufacturer="ESS",
    )


class DessMonitorEntity(CoordinatorEntity):
    """Base entity shared across DESS Monitor sensor, number, and select platforms."""

    def __init__(self, inverter_device: InverterDevice, coordinator: Any) -> None:
        """Initialize the base DESS Monitor entity."""
        super().__init__(coordinator)
        self._inverter_device = inverter_device

    @property
    def device_info(self) -> DeviceInfo:
        """Return device registry metadata for this inverter."""
        return build_device_info(self._inverter_device)

    @property
    def data(self) -> dict[str, Any] | None:
        """Return coordinator data payload for this inverter, or None if absent."""
        coordinator_data = self.coordinator.data
        if not isinstance(coordinator_data, dict):
            return None
        device_payload = coordinator_data.get(self._inverter_device.inverter_id)
        return device_payload if isinstance(device_payload, dict) else None

    @property
    def available(self) -> bool:
        """Return True if coordinator, inverter device, hub, and payload are available."""
        return (
            super().available
            and bool(self._inverter_device.online)
            and bool(self._inverter_device.hub.online)
            and self.data is not None
        )


class DynamicSettingEntityBase(DessMonitorEntity):
    """Base class for dynamic inverter control setting entities (number & select)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        inverter_device: InverterDevice,
        coordinator: Any,
        field_data: dict[str, Any],
    ) -> None:
        """Initialize shared metadata and polling cache for dynamic settings."""
        super().__init__(inverter_device, coordinator)
        self._field_data = field_data
        self._service_param_id: str = str(field_data["id"])
        self._last_updated: float | None = None
        self._attr_unique_id = (
            f"{self._inverter_device.inverter_id}_settings_{self._service_param_id}"
        )
        self._attr_name = f"{self._inverter_device.name} SET {field_data['name']}"

    @property
    def should_poll(self) -> bool:
        """Enable platform polling for on-demand control parameter reads."""
        return True

    def _is_cache_valid(self, now: float, *, force: bool = False) -> bool:
        """Return True if the last fetched setting value is still within TTL."""
        return (
            not force
            and self._last_updated is not None
            and (now - self._last_updated) < DYNAMIC_SETTING_CACHE_TTL
        )

    def _now(self) -> float:
        """Return monotonic timestamp for cache TTL tracking."""
        return time.monotonic()

    async def _async_fetch_ctrl_value(self) -> dict[str, Any] | None:
        """Fetch current control parameter value through the coordinator."""
        try:
            return await self.coordinator.async_get_ctrl_value(
                self._inverter_device.device_data,
                self._service_param_id,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Failed to fetch control value for %s (%s): %s",
                self._inverter_device.name,
                self._service_param_id,
                err,
            )
            return None

    async def _async_write_ctrl_value(self, param_value: str) -> bool:
        """Write control parameter value through the coordinator.

        Returns True on success (including when API returns None with err == 0),
        and False on exception or non-zero API error response.
        """
        try:
            result = await self.coordinator.async_set_ctrl_param(
                self._inverter_device.device_data,
                self._service_param_id,
                param_value,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Failed to set control value for %s (%s=%s): %s",
                self._inverter_device.name,
                self._service_param_id,
                param_value,
                err,
            )
            return False

        if isinstance(result, dict) and result.get("err", 0) != 0:
            _LOGGER.warning(
                "Setting %s (%s=%s) failed: %s",
                self._inverter_device.name,
                self._service_param_id,
                param_value,
                result,
            )
            return False

        return True
