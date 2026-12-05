"""Shared authentication session and base coordinator for DESS Monitor."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any, TypeVar

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from ..api import (
    AuthInvalidateError,
    DessApiClient,
    DessApiError,
    DessAuthError,
)
from ..api.helpers import set_inverter_output_priority
from ..const import (
    CONF_DEVICES,
    CONF_PASSWORD_HASH,
    CONF_USERNAME,
    TOKEN_REFRESH_MARGIN_SECONDS,
)
from ..util import filter_active_devices

try:
    import aiohttp

    _AIOHTTP_CLIENT_ERROR: tuple[type[BaseException], ...] = (aiohttp.ClientError,)
except ModuleNotFoundError:  # pragma: no cover - lightweight unit test environments
    _AIOHTTP_CLIENT_ERROR = ()

_LOGGER = logging.getLogger(__name__)
T = TypeVar("T")


async def safe_call(
    coro: Awaitable[T],
    default: T | None = None,
    *,
    label: str = "",
) -> T | None:
    """Await a coroutine, returning default on recoverable errors.

    Always re-raises asyncio.CancelledError and AuthInvalidateError so task
    cancellation and session expiration are never silently swallowed.
    """
    try:
        return await coro
    except (asyncio.CancelledError, AuthInvalidateError):
        raise
    except Exception as err:  # noqa: BLE001 - intentional isolation per API call
        _LOGGER.warning("Error during %s: %s", label or coro, err)
        return default


class DessAuthSession:
    """Shared DESS Monitor API client, authentication state, and device cache."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        client: DessApiClient | None = None,
    ) -> None:
        self.hass = hass
        self.config_entry = config_entry
        if client is not None:
            self.client: DessApiClient = client
            self.http_session: Any = getattr(client, "_session", None)
        else:
            self.http_session = async_get_clientsession(hass)
            self.client = DessApiClient(session=self.http_session)
        self.auth: dict[str, Any] | None = None
        self.auth_issued_at: int | None = None
        self.devices: list[dict[str, Any]] = []
        self._auth_lock = asyncio.Lock()

    def is_auth_valid(self, now: int | None = None) -> bool:
        """Return True if the cached auth token exists and is outside the refresh margin."""
        if not self.auth or self.auth_issued_at is None:
            return False
        expire = self.auth.get("expire")
        if expire is None:
            return False
        try:
            expire_seconds = int(expire)
        except (TypeError, ValueError):
            return False

        current_ts = int(time.time()) if now is None else now
        remaining = (self.auth_issued_at + expire_seconds) - current_ts
        return remaining > TOKEN_REFRESH_MARGIN_SECONDS

    async def async_create_auth(self) -> dict[str, Any]:
        """Force re-authentication and cache the resulting token and issue timestamp."""
        return await self.async_ensure_auth(force=True)

    async def async_ensure_auth(
        self,
        *,
        force: bool = False,
        stale_token: str | None = None,
    ) -> dict[str, Any]:
        """Ensure a valid authentication token is cached, refreshing under lock if needed.

        When ``stale_token`` is supplied (e.g. after ``ERR_NO_AUTH`` / ``ERR_SIGN``),
        only re-authenticates if another coroutine has not already rotated the token
        away from ``stale_token``, preventing concurrent logins from invalidating each
        other's fresh sessions.
        """
        if (
            not force
            and stale_token is None
            and self.is_auth_valid()
            and self.auth is not None
        ):
            return self.auth

        async with self._auth_lock:
            if self.auth is not None and self.is_auth_valid():
                if not force and (
                    stale_token is None or self.auth.get("token") != stale_token
                ):
                    return self.auth

            username = self.config_entry.data[CONF_USERNAME]
            password_hash = self.config_entry.data[CONF_PASSWORD_HASH]
            auth = await self.client.auth_user(username, password_hash)
            self.auth = auth
            self.auth_issued_at = int(time.time())
            return auth

    async def async_call_with_auth(
        self,
        func: Callable[[str, str], Awaitable[T]],
    ) -> T:
        """Execute an API callback with valid credentials, retrying once on token expiry."""
        auth = await self.async_ensure_auth()
        used_token = auth.get("token")
        try:
            return await func(auth["token"], auth["secret"])
        except AuthInvalidateError as err:
            _LOGGER.debug(
                "DESS auth token invalidated (%s); refreshing and retrying once", err
            )
            auth = await self.async_ensure_auth(
                force=used_token is None,
                stale_token=used_token,
            )
            return await func(auth["token"], auth["secret"])

    async def async_get_active_devices(self) -> list[dict[str, Any]]:
        """Fetch online devices and filter by configured device selection."""
        devices = await self.async_call_with_auth(
            lambda token, secret: self.client.get_devices(token, secret)
        )
        selected_ids = self.config_entry.options.get(CONF_DEVICES)
        self.devices = filter_active_devices(devices or [], selected_ids)
        return self.devices


class BaseDessCoordinator(DataUpdateCoordinator[dict[str, Any] | None]):
    """Base coordinator sharing auth session, device discovery, and control delegation."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        *,
        name: str,
        update_interval: timedelta | None,
        session: DessAuthSession | None = None,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=name,
            config_entry=config_entry,
            update_interval=update_interval,
            always_update=False,
        )
        self._session: DessAuthSession = (
            session if session is not None else DessAuthSession(hass, config_entry)
        )
        self.devices: list[dict[str, Any]] = []

    @property
    def session(self) -> DessAuthSession:
        """Return the underlying shared auth session."""
        return self._session

    @property
    def auth(self) -> dict[str, Any] | None:
        """Return the current auth payload from the shared session."""
        return self._session.auth

    @property
    def auth_issued_at(self) -> int | None:
        """Return the epoch timestamp when the current auth token was issued."""
        return self._session.auth_issued_at

    async def create_auth(self) -> dict[str, Any]:
        """Force re-authentication via the shared session."""
        return await self._session.async_create_auth()

    async def check_auth(self) -> dict[str, Any]:
        """Ensure authentication is valid via the shared session."""
        return await self._session.async_ensure_auth()

    async def get_active_devices(self) -> list[dict[str, Any]]:
        """Fetch and cache the list of active selected devices."""
        self.devices = await self._session.async_get_active_devices()
        return self.devices

    async def _async_setup(self) -> None:
        """Perform initial authentication and device discovery."""
        try:
            await self.check_auth()
            self.devices = await self.get_active_devices()
            _LOGGER.debug("%s setup devices count: %d", self.name, len(self.devices))
        except DessAuthError as err:
            raise ConfigEntryAuthFailed(
                f"Authentication failed during {self.name} setup: {err}"
            ) from err
        except (TimeoutError, DessApiError, *_AIOHTTP_CLIENT_ERROR) as err:
            raise UpdateFailed(
                f"Error communicating with DESS Monitor API during {self.name} setup: {err}"
            ) from err

    async def _async_execute_update(
        self,
        timeout_seconds: float,
        fetch_fn: Callable[[], Awaitable[T]],
    ) -> T:
        """Run a coordinator update with timeout, auth retry-once, and HA exception mapping."""
        try:
            async with asyncio.timeout(timeout_seconds):
                used_token = (
                    self._session.auth.get("token")
                    if isinstance(self._session.auth, dict)
                    else None
                )
                try:
                    return await fetch_fn()
                except AuthInvalidateError as err:
                    _LOGGER.debug(
                        "%s received AuthInvalidateError (%s); re-authenticating and retrying once",
                        self.name,
                        err,
                    )
                    current_token = (
                        self._session.auth.get("token")
                        if isinstance(self._session.auth, dict)
                        else None
                    )
                    stale_token = used_token or current_token
                    await self._session.async_ensure_auth(
                        force=stale_token is None,
                        stale_token=stale_token,
                    )
                    return await fetch_fn()
        except AuthInvalidateError as err:
            raise ConfigEntryAuthFailed(
                f"DESS Monitor session invalidated repeatedly: {err}"
            ) from err
        except DessAuthError as err:
            raise ConfigEntryAuthFailed(
                f"DESS Monitor authentication failed: {err}"
            ) from err
        except (TimeoutError, DessApiError, *_AIOHTTP_CLIENT_ERROR) as err:
            raise UpdateFailed(
                f"Error communicating with DESS Monitor API: {err}"
            ) from err

    async def async_get_ctrl_value(
        self,
        device_data: dict[str, Any],
        param_id: str,
    ) -> dict[str, Any] | None:
        """Read a device control parameter value using managed authentication."""
        return await self._session.async_call_with_auth(
            lambda token, secret: self._session.client.get_device_ctrl_value(
                token, secret, device_data, param_id
            )
        )

    async def async_set_ctrl_param(
        self,
        device_data: dict[str, Any],
        param_id: str,
        value: Any,
    ) -> dict[str, Any] | None:
        """Write a device control parameter value using managed authentication."""
        return await self._session.async_call_with_auth(
            lambda token, secret: self._session.client.set_ctrl_device_param(
                token, secret, device_data, param_id, str(value)
            )
        )

    async def async_set_output_priority(
        self,
        device_data: dict[str, Any],
        value: str,
        ctrl_fields: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Set inverter output priority using managed authentication."""
        return await self._session.async_call_with_auth(
            lambda token, secret: set_inverter_output_priority(
                token,
                secret,
                device_data,
                value,
                ctrl_fields=ctrl_fields,
                session=self._session.http_session,
            )
        )
