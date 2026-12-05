"""Config flow and options flow for the DESS Monitor integration."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant import config_entries, exceptions
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import selector

from .api import DessApiClient, DessApiError, DessAuthError
from .const import (
    CONF_DEVICES,
    CONF_DIRECT_REQUEST_PROTOCOL,
    CONF_DYNAMIC_SETTINGS,
    CONF_PASSWORD,
    CONF_PASSWORD_HASH,
    CONF_RAW_SENSORS,
    CONF_USERNAME,
    DOMAIN,
)
from .util import filter_active_devices

try:
    import aiohttp

    _AIOHTTP_CLIENT_ERROR: tuple[type[BaseException], ...] = (aiohttp.ClientError,)
except ModuleNotFoundError:  # pragma: no cover - lightweight unit test environments
    _AIOHTTP_CLIENT_ERROR = ()

_LOGGER = logging.getLogger(__name__)

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_DYNAMIC_SETTINGS, default=False): bool,
        vol.Optional(CONF_RAW_SENSORS, default=False): bool,
        vol.Optional(CONF_DIRECT_REQUEST_PROTOCOL, default=False): bool,
    }
)


def _build_credentials_schema(default_username: str = "") -> vol.Schema:
    """Build a credentials-only schema for reauth and reconfigure flows."""
    return vol.Schema(
        {
            vol.Required(CONF_USERNAME, default=default_username): str,
            vol.Required(CONF_PASSWORD): str,
        }
    )


def _build_device_selector(devices: list[dict[str, Any]]) -> Any:
    """Build a multi-select HA selector for available DESS devices."""
    return selector(
        {
            "select": {
                "multiple": True,
                "options": [
                    {
                        "value": str(device["pn"]),
                        "label": (
                            f"{device.get('devalias', device['pn'])}; "
                            f"pn: {device['pn']}; "
                            f"devcode: {device.get('devcode', 'unknown')}"
                        ),
                    }
                    for device in devices
                ],
            }
        }
    )


async def _async_fetch_auth_and_devices(
    hass: HomeAssistant,
    username: str,
    password_hash: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Authenticate and return active DESS devices using HA's shared HTTP session."""
    client = DessApiClient(session=async_get_clientsession(hass))
    try:
        auth = await client.auth_user(username, password_hash)
    except DessAuthError as err:
        raise InvalidAuth from err
    except (DessApiError, TimeoutError, *_AIOHTTP_CLIENT_ERROR) as err:
        raise CannotConnect from err

    try:
        devices = await client.get_devices(auth["token"], auth["secret"])
    except DessAuthError as err:
        raise InvalidAuth from err
    except (DessApiError, TimeoutError, *_AIOHTTP_CLIENT_ERROR) as err:
        raise CannotConnect from err

    return auth, filter_active_devices(devices or [])


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Validate user credentials and return auth metadata plus active devices."""
    username = data[CONF_USERNAME]
    password_hash = hashlib.sha1(data[CONF_PASSWORD].encode()).hexdigest()
    auth, active_devices = await _async_fetch_auth_and_devices(
        hass,
        username,
        password_hash,
    )
    return {
        "title": username,
        "auth": auth,
        "password_hash": password_hash,
        "devices": active_devices,
    }


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for DESS Monitor."""

    VERSION = 1

    def __init__(self) -> None:
        self._devices: list[dict[str, Any]] = []
        self._dynamic_settings: bool = False
        self._direct_request_protocol: bool = False
        self._raw_sensors: bool = False
        self._username: str | None = None
        self._password_hash: str | None = None
        self._info: dict[str, Any] | None = None

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.FlowResult:
        """Handle the initial credentials step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                info = await validate_input(self.hass, user_input)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except InvalidAuth:
                errors[CONF_USERNAME] = "invalid_auth"
            except Exception:  # noqa: BLE001 - surface unexpected flow errors safely
                _LOGGER.exception("Unexpected exception during DESS Monitor setup")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(user_input[CONF_USERNAME].strip().lower())
                self._abort_if_unique_id_configured()

                self._info = info
                self._username = user_input[CONF_USERNAME]
                self._password_hash = info["password_hash"]
                self._dynamic_settings = bool(
                    user_input.get(CONF_DYNAMIC_SETTINGS, False)
                )
                self._direct_request_protocol = bool(
                    user_input.get(CONF_DIRECT_REQUEST_PROTOCOL, False)
                )
                self._raw_sensors = bool(user_input.get(CONF_RAW_SENSORS, False))
                self._devices = info["devices"]
                return await self.async_step_select_devices()

        return self.async_show_form(
            step_id="user",
            data_schema=DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_select_devices(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.FlowResult:
        """Handle selecting which DESS devices to monitor."""
        errors: dict[str, str] = {}
        if user_input is not None:
            devices = user_input.get(CONF_DEVICES, [])
            if devices:
                title = (
                    self._info["title"]
                    if self._info is not None
                    else (self._username or DOMAIN)
                )
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_USERNAME: self._username,
                        CONF_PASSWORD_HASH: self._password_hash,
                    },
                    options={
                        CONF_DYNAMIC_SETTINGS: self._dynamic_settings,
                        CONF_DIRECT_REQUEST_PROTOCOL: self._direct_request_protocol,
                        CONF_DEVICES: devices,
                        CONF_RAW_SENSORS: self._raw_sensors,
                    },
                )
            errors[CONF_DEVICES] = "no_devices_selected"

        return self.async_show_form(
            step_id="select_devices",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICES): _build_device_selector(self._devices),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, Any],
    ) -> config_entries.FlowResult:
        """Handle initiation of reauthentication when credentials/session fail."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.FlowResult:
        """Confirm updated credentials during reauthentication."""
        entry = self._resolve_existing_entry(reconfigure=False)
        return await self._async_handle_credential_update(
            step_id="reauth_confirm",
            entry=entry,
            user_input=user_input,
            reason="reauth_successful",
        )

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.FlowResult:
        """Allow updating login credentials without recreating the entry or entities."""
        entry = self._resolve_existing_entry(reconfigure=True)
        return await self._async_handle_credential_update(
            step_id="reconfigure",
            entry=entry,
            user_input=user_input,
            reason="reconfigure_successful",
        )

    def _resolve_existing_entry(
        self,
        *,
        reconfigure: bool,
    ) -> config_entries.ConfigEntry:
        """Resolve the target ConfigEntry for reauth or reconfigure flows."""
        getter_name = "_get_reconfigure_entry" if reconfigure else "_get_reauth_entry"
        getter = getattr(self, getter_name, None)
        if callable(getter):
            return getter()
        entry_id = (getattr(self, "context", None) or {}).get("entry_id")
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if entry is None:
            raise ValueError("Target config entry could not be resolved")
        return entry

    async def _async_handle_credential_update(
        self,
        *,
        step_id: str,
        entry: config_entries.ConfigEntry,
        user_input: dict[str, Any] | None,
        reason: str,
    ) -> config_entries.FlowResult:
        """Validate new credentials and update the existing entry in place."""
        errors: dict[str, str] = {}
        default_username = str(entry.data.get(CONF_USERNAME, ""))

        if user_input is not None:
            default_username = str(user_input.get(CONF_USERNAME, default_username))
            try:
                info = await validate_input(self.hass, user_input)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except InvalidAuth:
                errors[CONF_USERNAME] = "invalid_auth"
            except Exception:  # noqa: BLE001 - surface unexpected flow errors safely
                _LOGGER.exception(
                    "Unexpected exception during DESS Monitor %s", step_id
                )
                errors["base"] = "unknown"
            else:
                data_updates = {
                    CONF_USERNAME: user_input[CONF_USERNAME],
                    CONF_PASSWORD_HASH: info["password_hash"],
                }
                return self.async_update_reload_and_abort(
                    entry,
                    title=info["title"],
                    data_updates=data_updates,
                    reason=reason,
                )

        return self.async_show_form(
            step_id=step_id,
            data_schema=_build_credentials_schema(default_username),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> OptionsFlow:
        """Return the options flow handler."""
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    """Handle DESS Monitor options."""

    def __init__(self) -> None:
        self._devices: list[dict[str, Any]] = []

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.FlowResult:
        """Manage the integration options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        errors: dict[str, str] = {}
        username = self.config_entry.data[CONF_USERNAME]
        password_hash = self.config_entry.data[CONF_PASSWORD_HASH]
        try:
            _, active_devices = await _async_fetch_auth_and_devices(
                self.hass,
                username,
                password_hash,
            )
            self._devices = active_devices
        except CannotConnect:
            errors["base"] = "cannot_connect"
            self._devices = self._fallback_configured_devices()
        except InvalidAuth:
            errors["base"] = "invalid_auth"
            self._devices = self._fallback_configured_devices()
        except Exception:  # noqa: BLE001 - prevent UI crash on unexpected API errors
            _LOGGER.exception("Unexpected exception while loading DESS Monitor options")
            errors["base"] = "unknown"
            self._devices = self._fallback_configured_devices()

        default_devices = self.config_entry.options.get(
            CONF_DEVICES,
            [str(device["pn"]) for device in self._devices],
        )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_DEVICES,
                        default=default_devices,
                    ): _build_device_selector(self._devices),
                    vol.Optional(
                        CONF_DYNAMIC_SETTINGS,
                        default=self.config_entry.options.get(
                            CONF_DYNAMIC_SETTINGS, False
                        ),
                    ): bool,
                    vol.Optional(
                        CONF_RAW_SENSORS,
                        default=self.config_entry.options.get(CONF_RAW_SENSORS, False),
                    ): bool,
                    vol.Optional(
                        CONF_DIRECT_REQUEST_PROTOCOL,
                        default=self.config_entry.options.get(
                            CONF_DIRECT_REQUEST_PROTOCOL, False
                        ),
                    ): bool,
                }
            ),
            errors=errors,
        )

    def _fallback_configured_devices(self) -> list[dict[str, Any]]:
        """Build placeholder device entries from already-configured IDs when API is unreachable."""
        configured = self.config_entry.options.get(CONF_DEVICES, [])
        return [
            {"pn": str(pn), "devalias": str(pn), "devcode": "unknown"}
            for pn in configured
        ]


class CannotConnect(exceptions.HomeAssistantError):
    """Error to indicate we cannot connect."""


class InvalidAuth(exceptions.HomeAssistantError):
    """Error to indicate there is invalid authentication."""
