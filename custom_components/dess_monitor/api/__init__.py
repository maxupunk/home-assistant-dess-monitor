"""Thin public facade for the DESS Monitor API package."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from custom_components.dess_monitor.api.client import (
    DEFAULT_HEADERS as headers,
    DEFAULT_TIMEOUT,
    DOMAIN_BASE_URL,
    DessApiClient,
    extract_device_identity,
    generate_params_signature,
    generate_signature,
)
from custom_components.dess_monitor.api.exceptions import (
    AuthInvalidateError,
    DessApiError,
    DessAuthError,
    DessRequestError,
)

_default_client = DessApiClient()


def _client_for(session: Any = None) -> DessApiClient:
    return _default_client if session is None else DessApiClient(session=session)


async def auth_user(
    username: str,
    password_hash: str,
    *,
    session: Any = None,
) -> dict[str, Any]:
    """Authenticate user credentials against the DESS Monitor API."""
    return await _client_for(session).auth_user(username, password_hash)


async def create_auth_api_request(
    token: str,
    secret: str,
    params: Mapping[str, Any],
    raise_error: bool = True,
    *,
    session: Any = None,
) -> Any:
    """Send a signed request to the ``/public/`` DESS API endpoint."""
    return await _client_for(session).create_auth_api_request(
        token, secret, params, raise_error=raise_error
    )


async def create_auth_api_remote_request(
    token: str,
    secret: str,
    params: Mapping[str, Any],
    raise_error: bool = True,
    *,
    session: Any = None,
) -> Any:
    """Send a signed request to the ``/remote/`` DESS API endpoint."""
    return await _client_for(session).create_auth_api_remote_request(
        token, secret, params, raise_error=raise_error
    )


async def get_devices(
    token: str,
    secret: str,
    params: Mapping[str, Any] | None = None,
    *,
    session: Any = None,
) -> list[dict[str, Any]]:
    """List devices registered to the authenticated account."""
    return await _client_for(session).get_devices(token, secret, params)


async def get_device_energy_flow(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    *,
    session: Any = None,
) -> Any:
    """Query energy flow telemetry for a device."""
    return await _client_for(session).get_device_energy_flow(
        token, secret, device_identity
    )


async def get_device_last_data(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    *,
    session: Any = None,
) -> Any:
    """Query latest device telemetry snapshot."""
    return await _client_for(session).get_device_last_data(
        token, secret, device_identity
    )


async def get_device_pars(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    *,
    session: Any = None,
) -> Any:
    """Query device parameters list."""
    return await _client_for(session).get_device_pars(token, secret, device_identity)


async def get_device_ctrl_value(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    param_id: str,
    *,
    session: Any = None,
) -> Any:
    """Query a specific control field's current value."""
    return await _client_for(session).get_device_ctrl_value(
        token, secret, device_identity, param_id
    )


async def get_device_ctrl_fields(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    *,
    session: Any = None,
) -> Any:
    """Query available control fields and options for a device."""
    return await _client_for(session).get_device_ctrl_fields(
        token, secret, device_identity
    )


async def get_device_fields(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    *,
    session: Any = None,
) -> Any:
    """Query available data fields for a device."""
    return await _client_for(session).get_device_fields(token, secret, device_identity)


async def get_device_historical_data(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    date: str | None = None,
    *,
    session: Any = None,
) -> Any:
    """Query one-day paged historical data for ``date`` (YYYY-MM-DD)."""
    return await _client_for(session).get_device_historical_data(
        token, secret, device_identity, date=date
    )


async def get_collectors(
    token: str,
    secret: str,
    params: Mapping[str, Any] | None = None,
    *,
    session: Any = None,
) -> Any:
    """Query collector devices for the account."""
    return await _client_for(session).get_collectors(token, secret, params)


async def set_ctrl_device_param(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    param_id: str,
    value: str,
    *,
    session: Any = None,
) -> Any:
    """Set a control parameter on a device."""
    return await _client_for(session).set_ctrl_device_param(
        token, secret, device_identity, param_id, value
    )


async def send_device_direct_command(
    token: str,
    secret: str,
    device_identity: Mapping[str, Any],
    cmd: str,
    *,
    session: Any = None,
) -> Any:
    """Send a raw hex direct protocol command to a device."""
    return await _client_for(session).send_device_direct_command(
        token, secret, device_identity, cmd
    )


__all__ = [
    "AuthInvalidateError",
    "DEFAULT_TIMEOUT",
    "DOMAIN_BASE_URL",
    "DessApiClient",
    "DessApiError",
    "DessAuthError",
    "DessRequestError",
    "auth_user",
    "create_auth_api_remote_request",
    "create_auth_api_request",
    "extract_device_identity",
    "generate_params_signature",
    "generate_signature",
    "get_collectors",
    "get_device_ctrl_fields",
    "get_device_ctrl_value",
    "get_device_energy_flow",
    "get_device_fields",
    "get_device_historical_data",
    "get_device_last_data",
    "get_device_pars",
    "get_devices",
    "headers",
    "send_device_direct_command",
    "set_ctrl_device_param",
]
