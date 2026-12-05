"""Main polling coordinator for DESS Monitor cloud telemetry."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from ..api.helpers import (
    get_inverter_output_priority,
    resolve_output_priority_fallback,
    resolve_param,
)
from ..const import (
    DEFAULT_MAIN_SCAN_INTERVAL,
    EXTRA_CTRL_VALUE_IDS,
    MAIN_COORDINATOR_TIMEOUT,
)
from .base import BaseDessCoordinator, DessAuthSession, safe_call

_LOGGER = logging.getLogger(__name__)


class MainCoordinator(BaseDessCoordinator):
    """Coordinator polling standard cloud API endpoints for all active devices."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        session: DessAuthSession | None = None,
    ) -> None:
        super().__init__(
            hass,
            config_entry,
            name="Main coordinator",
            update_interval=timedelta(seconds=DEFAULT_MAIN_SCAN_INTERVAL),
            session=session,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch cloud telemetry and control metadata for all selected devices."""
        return await self._async_execute_update(
            MAIN_COORDINATOR_TIMEOUT,
            self._async_fetch_all_devices,
        )

    async def _async_fetch_all_devices(self) -> dict[str, Any]:
        _LOGGER.debug("Updating main coordinator data")
        self.devices = await self.get_active_devices()
        auth = await self.check_auth()

        token: str = auth["token"]
        secret: str = auth["secret"]

        tasks = [
            self._async_build_device_data(token, secret, device)
            for device in self.devices
        ]
        device_data = await asyncio.gather(*tasks)
        return dict(device_data)

    async def _async_build_device_data(
        self,
        token: str,
        secret: str,
        device: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        pn = device["pn"]
        client = self._session.client

        last_data, energy_flow, pars, raw_ctrl_fields = await asyncio.gather(
            safe_call(
                client.get_device_last_data(token, secret, device),
                default={},
                label=f"get_device_last_data:{pn}",
            ),
            safe_call(
                client.get_device_energy_flow(token, secret, device),
                default={},
                label=f"get_device_energy_flow:{pn}",
            ),
            safe_call(
                client.get_device_pars(token, secret, device),
                default={},
                label=f"get_device_pars:{pn}",
            ),
            safe_call(
                client.get_device_ctrl_fields(token, secret, device),
                default={"field": []},
                label=f"get_device_ctrl_fields:{pn}",
            ),
        )

        ctrl_fields: dict[str, Any] = (
            raw_ctrl_fields if isinstance(raw_ctrl_fields, dict) else {"field": []}
        )

        output_priority = await safe_call(
            get_inverter_output_priority(
                token,
                secret,
                ctrl_fields,
                device,
                session=self._session.http_session,
            ),
            default=None,
            label=f"get_inverter_output_priority:{pn}",
        )
        if output_priority is None:
            pars_dict = last_data.get("pars") if isinstance(last_data, dict) else None
            output_priority = resolve_output_priority_fallback(pars_dict, ctrl_fields)

        ctrl_values: dict[str, str] = {}
        for ctrl_id in EXTRA_CTRL_VALUE_IDS:
            try:
                if resolve_param(ctrl_fields, {"id": ctrl_id}, case_insensitive=True) is None:
                    continue
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Failed to resolve ctrl_id %s for %s: %s", ctrl_id, pn, err)
                continue

            ctrl_val = await safe_call(
                client.get_device_ctrl_value(token, secret, device, ctrl_id),
                default=None,
                label=f"get_device_ctrl_value:{pn}:{ctrl_id}",
            )
            if isinstance(ctrl_val, dict) and ctrl_val.get("val") is not None:
                ctrl_values[ctrl_id] = str(ctrl_val["val"])

        return pn, {
            "last_data": last_data if last_data is not None else {},
            "energy_flow": energy_flow if energy_flow is not None else {},
            "pars": pars if pars is not None else {},
            "device": device,
            "ctrl_fields": ctrl_fields.get("field", []),
            "device_extra": {
                "output_priority": output_priority,
                "ctrl_values": ctrl_values,
            },
        }
