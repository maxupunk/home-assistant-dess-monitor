"""The DESS Monitor integration."""

from __future__ import annotations

from typing import Any

try:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.const import Platform
    from homeassistant.core import HomeAssistant

    _HAS_HOMEASSISTANT = True
except ModuleNotFoundError:
    _HAS_HOMEASSISTANT = False
    ConfigEntry = Any
    Platform = Any
    HomeAssistant = Any

if _HAS_HOMEASSISTANT:
    from . import hub
    from .const import CONF_USERNAME, OPTION_KEYS
    from .coordinators.base import DessAuthSession
    from .coordinators.coordinator import MainCoordinator
    from .coordinators.direct_coordinator import DirectCoordinator

PLATFORMS = [Platform.SENSOR, Platform.SELECT, Platform.NUMBER] if _HAS_HOMEASSISTANT else []
HubConfigEntry = ConfigEntry[hub.Hub] if _HAS_HOMEASSISTANT else Any


async def async_setup_entry(hass: HomeAssistant, entry: HubConfigEntry) -> bool:
    """Set up DESS Monitor from a config entry."""
    if not _HAS_HOMEASSISTANT:
        raise RuntimeError("homeassistant is required to run this integration")

    await _migrate_data_to_options(hass, entry)

    session = DessAuthSession(hass, entry)
    main_coordinator = MainCoordinator(hass, entry, session=session)
    direct_coordinator = DirectCoordinator(hass, entry, session=session)

    await main_coordinator.async_config_entry_first_refresh()
    await direct_coordinator.async_config_entry_first_refresh()

    entry.runtime_data = hub.Hub(
        hass,
        entry.data[CONF_USERNAME],
        main_coordinator,
        direct_coordinator,
    )
    await entry.runtime_data.init()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HubConfigEntry) -> bool:
    """Unload a config entry."""
    if not _HAS_HOMEASSISTANT:
        raise RuntimeError("homeassistant is required to run this integration")

    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the integration when options are updated."""
    if not _HAS_HOMEASSISTANT:
        raise RuntimeError("homeassistant is required to run this integration")

    await hass.config_entries.async_reload(entry.entry_id)


async def _migrate_data_to_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Move legacy option fields stored in entry.data into entry.options."""
    if not _HAS_HOMEASSISTANT:
        return

    new_data = dict(entry.data)
    new_options = dict(entry.options)
    migrated = False
    for field in OPTION_KEYS:
        if field in new_data:
            new_options[field] = new_data.pop(field)
            migrated = True

    if migrated:
        hass.config_entries.async_update_entry(
            entry,
            data=new_data,
            options=new_options,
        )
