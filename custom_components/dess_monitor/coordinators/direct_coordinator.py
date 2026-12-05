"""Direct request protocol coordinator for DESS Monitor."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from ..api.helpers import get_direct_data
from ..const import (
    CONF_DIRECT_REQUEST_PROTOCOL,
    DEFAULT_DIRECT_SCAN_INTERVAL,
    DIRECT_COORDINATOR_TIMEOUT,
)
from .base import BaseDessCoordinator, DessAuthSession, safe_call

_LOGGER = logging.getLogger(__name__)


class DirectCoordinator(BaseDessCoordinator):
    """Coordinator polling inverter direct protocol commands (QPIGS/QPIGS2/QPIRI)."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        session: DessAuthSession | None = None,
    ) -> None:
        self._enabled = bool(
            config_entry.options.get(CONF_DIRECT_REQUEST_PROTOCOL, False)
        )
        super().__init__(
            hass,
            config_entry,
            name="Direct request sensor",
            update_interval=(
                timedelta(seconds=DEFAULT_DIRECT_SCAN_INTERVAL)
                if self._enabled
                else None
            ),
            session=session,
        )

    @property
    def is_enabled(self) -> bool:
        """Return True if direct request protocol polling is enabled."""
        return self._enabled

    async def _async_setup(self) -> None:
        """Skip remote setup when direct request protocol is disabled."""
        if not self._enabled:
            self.devices = []
            return
        if self._session.devices:
            await self.check_auth()
            self.devices = list(self._session.devices)
            return
        await super()._async_setup()

    async def _async_update_data(self) -> dict[str, Any] | None:
        """Fetch direct inverter protocol snapshots when enabled."""
        if not self._enabled:
            return None

        return await self._async_execute_update(
            DIRECT_COORDINATOR_TIMEOUT,
            self._async_fetch_all_devices,
        )

    async def _async_fetch_all_devices(self) -> dict[str, Any]:
        _LOGGER.debug("Updating direct coordinator data")
        self.devices = (
            list(self._session.devices)
            if self._session.devices
            else await self.get_active_devices()
        )
        auth = await self.check_auth()

        token: str = auth["token"]
        secret: str = auth["secret"]

        tasks = [
            self._async_fetch_device_data(token, secret, device)
            for device in self.devices
        ]
        results = await asyncio.gather(*tasks)
        return dict(results)

    async def _async_fetch_device_data(
        self,
        token: str,
        secret: str,
        device: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """Query direct commands sequentially per device to avoid saturating the dongle."""
        pn = device["pn"]
        http_session = self._session.http_session
        qpigs = await safe_call(
            get_direct_data(token, secret, device, "QPIGS", session=http_session),
            default=None,
            label=f"direct:QPIGS:{pn}",
        )
        qpigs2 = await safe_call(
            get_direct_data(token, secret, device, "QPIGS2", session=http_session),
            default=None,
            label=f"direct:QPIGS2:{pn}",
        )
        qpiri = await safe_call(
            get_direct_data(token, secret, device, "QPIRI", session=http_session),
            default=None,
            label=f"direct:QPIRI:{pn}",
        )
        return pn, {
            "qpigs": qpigs,
            "qpigs2": qpigs2,
            "qpiri": qpiri,
        }
