"""Typed exceptions for the DESS Monitor API layer."""

from __future__ import annotations


class DessApiError(Exception):
    """Base exception for all DESS Monitor API errors."""

    def __init__(
        self,
        message: str = "",
        *,
        err_code: int | None = None,
        desc: str | None = None,
    ) -> None:
        super().__init__(message)
        self.err_code = err_code
        self.desc = desc


class DessAuthError(DessApiError):
    """Raised when DESS Monitor authentication fails."""


class AuthInvalidateError(DessAuthError):
    """Raised when the current DESS Monitor auth token has been invalidated (err == 10)."""


class DessRequestError(DessApiError):
    """Raised when a DESS Monitor HTTP or API request fails."""


__all__ = [
    "DessApiError",
    "DessAuthError",
    "AuthInvalidateError",
    "DessRequestError",
]
