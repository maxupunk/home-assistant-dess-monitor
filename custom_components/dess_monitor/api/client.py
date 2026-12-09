"""Async HTTP client for the DESS Monitor web API."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime
import hashlib
import logging
import time
from typing import Any, Final
import urllib.parse

from custom_components.dess_monitor.api.exceptions import (
    AuthInvalidateError,
    DessAuthError,
    DessRequestError,
)

try:
    import aiohttp
    from aiohttp import ClientTimeout
except ModuleNotFoundError:
    aiohttp = None  # type: ignore[assignment]
    ClientTimeout = None  # type: ignore[assignment]

_LOGGER = logging.getLogger(__name__)

DOMAIN_BASE_URL: Final[str] = "web.dessmonitor.com"
AUTH_SIGN_ERR_CODE: Final[int] = 4
AUTH_INVALIDATE_ERR_CODE: Final[int] = 10
AUTH_INVALIDATE_ERR_CODES: Final[frozenset[int]] = frozenset(
    {AUTH_SIGN_ERR_CODE, AUTH_INVALIDATE_ERR_CODE}
)
# Login error codes that signal a cloud-side failure, not bad credentials:
# 1 = generic ERR_FAIL (seen as "往ppr写入用户数据失败，response为null"),
# >= 6000 = BPPE gateway failures ("BPPE-API调用失败").
AUTH_TRANSIENT_ERR_CODE: Final[int] = 1
AUTH_TRANSIENT_ERR_MIN_GATEWAY: Final[int] = 6000


def is_transient_auth_error(err_code: Any) -> bool:
    """Return True when a login error code is a server-side (retryable) failure."""
    if not isinstance(err_code, int) or isinstance(err_code, bool):
        return False
    return err_code == AUTH_TRANSIENT_ERR_CODE or err_code >= AUTH_TRANSIENT_ERR_MIN_GATEWAY


DEFAULT_COMPANY_KEY: Final[str] = "bnrl_frRFjEz8Mkn"
DEFAULT_SOURCE: Final[str] = "1"
DEFAULT_I18N: Final[str] = "en_US"

DEFAULT_TIMEOUT: Any = (
    ClientTimeout(total=15, connect=10) if ClientTimeout is not None else None
)

DEFAULT_HEADERS: Final[dict[str, str]] = {
    "Host": DOMAIN_BASE_URL,
    "Origin": DOMAIN_BASE_URL,
    "Referer": "https://www.dessmonitor.com/",
    "DNT": "1",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/133.0.0.0 Safari/537.36"
    ),
}

_DEVICE_IDENTITY_KEYS: Final[tuple[str, ...]] = ("devaddr", "devcode", "pn", "sn")


def extract_device_identity(device: Mapping[str, Any]) -> dict[str, Any]:
    """Extract the four required DESS API device identity fields."""
    if not isinstance(device, Mapping):
        raise DessRequestError("Invalid device identity: expected a mapping")
    missing = [key for key in _DEVICE_IDENTITY_KEYS if key not in device]
    if missing:
        raise DessRequestError(
            f"Invalid device identity: missing required keys {missing}"
        )
    return {key: device[key] for key in _DEVICE_IDENTITY_KEYS}


def generate_signature(
    salt: int,
    secret: str,
    token: str,
    params: Mapping[str, Any],
) -> str:
    """Generate SHA-1 request signature for authenticated DESS API endpoints."""
    qs = urllib.parse.urlencode(params, doseq=False, safe="@")
    return hashlib.sha1(f"{salt}{secret}{token}&{qs}".encode()).hexdigest()


def generate_params_signature(
    token: str,
    secret: str,
    params: Mapping[str, Any],
    *,
    salt: int | None = None,
) -> dict[str, Any]:
    """Attach ``sign``, ``salt``, and ``token`` to request parameters."""
    effective_salt = int(time.time()) if salt is None else salt
    return {
        "sign": generate_signature(effective_salt, secret, token, params),
        "salt": effective_salt,
        "token": token,
        **params,
    }


def _build_url(base_url: str, endpoint: str, payload: Mapping[str, Any]) -> str:
    clean_endpoint = endpoint.strip("/")
    query = urllib.parse.urlencode(payload, doseq=False, safe="@")
    return f"https://{base_url}/{clean_endpoint}/?{query}"


class DessApiClient:
    """Async HTTP client for DESS Monitor API with optional shared ClientSession."""

    def __init__(
        self,
        session: Any = None,
        max_concurrency: int = 10,
        *,
        base_url: str = DOMAIN_BASE_URL,
        timeout: Any = None,
    ) -> None:
        self._session = session
        self._max_concurrency = max(1, int(max_concurrency))
        self._base_url = base_url
        self._timeout = timeout if timeout is not None else DEFAULT_TIMEOUT
        self._semaphore: asyncio.Semaphore | None = None
        self._semaphore_loop: asyncio.AbstractEventLoop | None = None

    def _get_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._semaphore is None or self._semaphore_loop is not loop:
            self._semaphore = asyncio.Semaphore(self._max_concurrency)
            self._semaphore_loop = loop
        return self._semaphore

    async def _execute_get_json(self, session: Any, url: str) -> dict[str, Any]:
        request_kwargs: dict[str, Any] = {"headers": DEFAULT_HEADERS}
        if self._timeout is not None:
            request_kwargs["timeout"] = self._timeout
        try:
            async with session.get(url, **request_kwargs) as response:
                status = getattr(response, "status", 200)
                if status >= 400:
                    raise DessRequestError(
                        f"DESS API HTTP error {status}",
                        err_code=status,
                    )
                body = await response.json()
        except DessRequestError:
            raise
        except Exception as err:
            raise DessRequestError(f"DESS API request failed: {err}") from err

        if not isinstance(body, dict) or "err" not in body:
            raise DessRequestError(
                f"Unexpected DESS API response payload: {type(body).__name__}"
            )
        return body

    async def _request_json(
        self,
        endpoint: str,
        payload: Mapping[str, Any],
        *,
        use_semaphore: bool = True,
    ) -> dict[str, Any]:
        url = _build_url(self._base_url, endpoint, payload)

        async def _do_request(active_session: Any) -> dict[str, Any]:
            if use_semaphore:
                async with self._get_semaphore():
                    return await self._execute_get_json(active_session, url)
            return await self._execute_get_json(active_session, url)

        if self._session is not None:
            return await _do_request(self._session)

        if aiohttp is None or self._timeout is None:
            raise RuntimeError("aiohttp is required to use the DESS API client")

        async with aiohttp.ClientSession(timeout=self._timeout) as temp_session:
            return await _do_request(temp_session)

    async def _auth_request(
        self,
        token: str,
        secret: str,
        params: Mapping[str, Any],
        *,
        endpoint: str = "public",
        raise_error: bool = True,
    ) -> Any:
        payload = generate_params_signature(token, secret, params)
        body = await self._request_json(endpoint, payload, use_semaphore=True)
        err_code = body.get("err")
        if err_code == 0:
            return body.get("dat")

        desc = body.get("desc")
        if err_code in AUTH_INVALIDATE_ERR_CODES:
            raise AuthInvalidateError(
                f"Authentication invalidated (err={err_code}): {desc}",
                err_code=err_code,
                desc=desc,
            )

        if raise_error:
            raise DessRequestError(
                f"Error {err_code} while creating auth api request: {desc}",
                err_code=err_code,
                desc=desc,
            )
        return body

    async def _device_action(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
        action: str,
        *,
        extra: Mapping[str, Any] | None = None,
        include_i18n: bool = True,
        raise_error: bool = True,
    ) -> Any:
        payload: dict[str, Any] = {
            "action": action,
            "source": DEFAULT_SOURCE,
        }
        if include_i18n:
            payload["i18n"] = DEFAULT_I18N
        if extra:
            payload.update(extra)
        payload.update(extract_device_identity(device_identity))
        return await self._auth_request(
            token,
            secret,
            payload,
            endpoint="public",
            raise_error=raise_error,
        )

    async def auth_user(self, username: str, password_hash: str) -> dict[str, Any]:
        """Authenticate user credentials and return token metadata."""
        params = {
            "action": "authSource",
            "usr": username,
            "source": DEFAULT_SOURCE,
            "company-key": DEFAULT_COMPANY_KEY,
        }
        qs = urllib.parse.urlencode(params, doseq=False, safe="@")
        salt = int(time.time())
        sign = hashlib.sha1(f"{salt}{password_hash}&{qs}".encode()).hexdigest()
        payload = {
            "sign": sign,
            "salt": salt,
            **params,
        }
        body = await self._request_json("public", payload, use_semaphore=False)
        err_code = body.get("err")
        if err_code != 0:
            desc = body.get("desc")
            _LOGGER.warning(
                "Error %s while authenticating user %s: %s",
                err_code,
                username,
                desc,
            )
            if is_transient_auth_error(err_code):
                # Server-side failure (e.g. ERR_FAIL "...response为null" or
                # BPPE gateway errors): the credentials are not the problem, so
                # let Home Assistant retry instead of starting a reauth flow.
                raise DessRequestError(
                    f"Transient DESS authentication failure (err={err_code}): {desc}",
                    err_code=err_code,
                    desc=desc,
                )
            raise DessAuthError(
                f"ErrorAuthFailed (err={err_code}): {desc}",
                err_code=err_code,
                desc=desc,
            )
        data = body.get("dat")
        if not isinstance(data, Mapping):
            raise DessAuthError("Authentication response missing 'dat' object")
        required = ("token", "secret", "expire", "uid", "usr")
        missing = [key for key in required if key not in data]
        if missing:
            raise DessAuthError(f"Authentication response missing fields: {missing}")
        return {key: data[key] for key in required}

    async def create_auth_api_request(
        self,
        token: str,
        secret: str,
        params: Mapping[str, Any],
        raise_error: bool = True,
    ) -> Any:
        """Send a signed request to the ``/public/`` API endpoint."""
        return await self._auth_request(
            token,
            secret,
            params,
            endpoint="public",
            raise_error=raise_error,
        )

    async def create_auth_api_remote_request(
        self,
        token: str,
        secret: str,
        params: Mapping[str, Any],
        raise_error: bool = True,
    ) -> Any:
        """Send a signed request to the ``/remote/`` API endpoint."""
        return await self._auth_request(
            token,
            secret,
            params,
            endpoint="remote",
            raise_error=raise_error,
        )

    async def get_devices(
        self,
        token: str,
        secret: str,
        params: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """List devices registered to the authenticated account."""
        payload: dict[str, Any] = {
            "action": "webQueryDeviceEs",
            "i18n": DEFAULT_I18N,
            "source": DEFAULT_SOURCE,
            "page": "0",
            "pagesize": "15",
            **(params or {}),
        }
        devices_response = await self._auth_request(token, secret, payload)
        if not isinstance(devices_response, Mapping) or "device" not in devices_response:
            raise DessRequestError("Devices response missing 'device' list")
        return list(devices_response["device"])

    async def get_device_energy_flow(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
    ) -> Any:
        """Query energy flow telemetry for a device."""
        return await self._device_action(
            token, secret, device_identity, "webQueryDeviceEnergyFlowEs"
        )

    async def get_device_last_data(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
    ) -> Any:
        """Query latest device telemetry snapshot."""
        return await self._device_action(
            token, secret, device_identity, "querySPDeviceLastData"
        )

    async def get_device_pars(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
    ) -> Any:
        """Query device parameters list."""
        return await self._device_action(
            token, secret, device_identity, "queryDeviceParsEs"
        )

    async def get_device_ctrl_value(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
        param_id: str,
    ) -> Any:
        """Query a specific control field's current value."""
        return await self._device_action(
            token,
            secret,
            device_identity,
            "queryDeviceCtrlValue",
            extra={"id": param_id},
            raise_error=False,
        )

    async def get_device_ctrl_fields(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
    ) -> Any:
        """Query available control fields and options for a device."""
        return await self._device_action(
            token, secret, device_identity, "queryDeviceCtrlField"
        )

    async def get_device_fields(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
    ) -> Any:
        """Query available data fields for a device."""
        return await self._device_action(
            token, secret, device_identity, "queryDeviceFields"
        )

    async def get_device_historical_data(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
        date: str | None = None,
    ) -> Any:
        """Query one-day paged historical data for ``date`` (YYYY-MM-DD)."""
        target_date = date or datetime.now().strftime("%Y-%m-%d")
        return await self._device_action(
            token,
            secret,
            device_identity,
            "queryDeviceDataOneDayPaging",
            extra={
                "page": "0",
                "pagesize": "15",
                "date": target_date,
            },
        )

    async def get_collectors(
        self,
        token: str,
        secret: str,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        """Query collector devices for the account."""
        payload: dict[str, Any] = {
            "action": "webQueryCollectorsEs",
            "source": DEFAULT_SOURCE,
            "devtype": "2304",
            "page": "0",
            "pagesize": "15",
            **(params or {}),
        }
        return await self._auth_request(token, secret, payload)

    async def set_ctrl_device_param(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
        param_id: str,
        value: str,
    ) -> Any:
        """Set a control parameter on a device."""
        return await self._device_action(
            token,
            secret,
            device_identity,
            "ctrlDevice",
            extra={"id": param_id, "val": str(value)},
        )

    async def send_device_direct_command(
        self,
        token: str,
        secret: str,
        device_identity: Mapping[str, Any],
        cmd: str,
    ) -> Any:
        """Send a raw hex direct protocol command to a device."""
        return await self._device_action(
            token,
            secret,
            device_identity,
            "sendCmdToDevice",
            extra={"cmd": cmd},
            include_i18n=False,
        )


__all__ = [
    "AUTH_INVALIDATE_ERR_CODE",
    "AUTH_INVALIDATE_ERR_CODES",
    "AUTH_SIGN_ERR_CODE",
    "DEFAULT_HEADERS",
    "DEFAULT_TIMEOUT",
    "DOMAIN_BASE_URL",
    "DessApiClient",
    "extract_device_identity",
    "generate_params_signature",
    "generate_signature",
]
