"""Hub and device representations for the DESS Monitor integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .const import MANUFACTURER
from .coordinators.coordinator import MainCoordinator
from .coordinators.direct_coordinator import DirectCoordinator

_LOGGER = logging.getLogger(__name__)


class Hub:
    """Integration runtime container holding coordinators and discovered devices."""

    manufacturer = MANUFACTURER

    def __init__(
        self,
        hass: HomeAssistant,
        username: str,
        coordinator: MainCoordinator,
        direct_coordinator: DirectCoordinator | None = None,
    ) -> None:
        self._username = username
        self._hass = hass
        self._name = username
        self.coordinator = coordinator
        self.direct_coordinator = direct_coordinator
        self._id = username.lower()
        self.items: list[InverterDevice] = []
        self.online: bool = True
        _LOGGER.debug("Initialized DESS Monitor hub for %s", username)

    @property
    def hub_id(self) -> str:
        """Return the normalized identifier for this hub."""
        return self._id

    async def init(self) -> None:
        """Build InverterDevice wrappers for the coordinator's active devices (idempotent)."""
        devices = self.coordinator.devices
        self.items = [
            InverterDevice(
                f"{device['pn']}",
                f"{device['devalias']}",
                device,
                self,
            )
            for device in devices
        ]


class InverterDevice:
    """Representation of a single DESS Monitor inverter device."""

    def __init__(
        self,
        inverter_pn: str,
        name: str,
        device_data: dict[str, Any],
        hub: Hub,
    ) -> None:
        self._id = inverter_pn
        self.hub = hub
        self.device_data = device_data
        self.name = name
        self.firmware_version = "0.0.1"
        self.model = "DESS Device"

    @property
    def inverter_id(self) -> str:
        """Return the inverter PN identifier."""
        return self._id

    @property
    def online(self) -> bool:
        """Return True when the inverter is present in the latest coordinator data."""
        data = self.hub.coordinator.data
        if data is None:
            return False
        return self.inverter_id in data
