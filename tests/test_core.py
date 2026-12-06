"""Unit tests for Core, Hub, Coordinators, ConfigFlow, Diagnostics, and Util."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import types
import unittest
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

PROJECT_ROOT = str(Path(__file__).resolve().parents[1])
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from custom_components.dess_monitor import const, util


def _build_ha_stubs() -> dict[str, types.ModuleType]:
    """Create minimal Home Assistant & voluptuous module stubs for offline unit testing."""
    modules: dict[str, types.ModuleType] = {}

    # voluptuous stub
    vol = types.ModuleType("voluptuous")

    class _Marker:
        def __init__(self, key: str, default: Any = None) -> None:
            self.schema = key
            self.default = default

        def __hash__(self) -> int:
            return hash(self.schema)

        def __eq__(self, other: object) -> bool:
            if isinstance(other, _Marker):
                return self.schema == other.schema
            return self.schema == other

    class _Schema:
        def __init__(self, schema: dict[Any, Any]) -> None:
            self.schema = schema

        def __call__(self, value: Any) -> Any:
            return value

    vol.Schema = _Schema  # type: ignore[attr-defined]
    vol.Required = lambda key, default=None: _Marker(key, default)  # type: ignore[attr-defined]
    vol.Optional = lambda key, default=None: _Marker(key, default)  # type: ignore[attr-defined]
    modules["voluptuous"] = vol

    # homeassistant root
    ha = types.ModuleType("homeassistant")
    modules["homeassistant"] = ha

    # homeassistant.const
    ha_const = types.ModuleType("homeassistant.const")

    class Platform:
        SENSOR = "sensor"
        SELECT = "select"
        NUMBER = "number"

    ha_const.Platform = Platform  # type: ignore[attr-defined]
    modules["homeassistant.const"] = ha_const

    # homeassistant.core
    ha_core = types.ModuleType("homeassistant.core")

    class HomeAssistant:
        pass

    ha_core.HomeAssistant = HomeAssistant  # type: ignore[attr-defined]
    ha_core.callback = lambda fn: fn  # type: ignore[attr-defined]
    modules["homeassistant.core"] = ha_core

    # homeassistant.exceptions
    ha_exc = types.ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        pass

    class ConfigEntryAuthFailed(HomeAssistantError):
        pass

    ha_exc.HomeAssistantError = HomeAssistantError  # type: ignore[attr-defined]
    ha_exc.ConfigEntryAuthFailed = ConfigEntryAuthFailed  # type: ignore[attr-defined]
    modules["homeassistant.exceptions"] = ha_exc
    ha.exceptions = ha_exc  # type: ignore[attr-defined]

    # homeassistant.config_entries
    ha_ce = types.ModuleType("homeassistant.config_entries")

    class _ConfigEntryMeta(type):
        def __getitem__(cls, _item: Any) -> type:
            return cls

    class ConfigEntry(metaclass=_ConfigEntryMeta):
        def __init__(
            self,
            entry_id: str = "entry_1",
            title: str = "test@example.com",
            data: dict[str, Any] | None = None,
            options: dict[str, Any] | None = None,
        ) -> None:
            self.entry_id = entry_id
            self.title = title
            self.data = dict(data or {})
            self.options = dict(options or {})
            self.runtime_data: Any = None
            self._unload_callbacks: list[Any] = []
            self._update_listeners: list[Any] = []

        def async_on_unload(self, cb: Any) -> None:
            self._unload_callbacks.append(cb)

        def add_update_listener(self, cb: Any) -> Any:
            self._update_listeners.append(cb)
            return cb

    class AbortFlow(Exception):
        def __init__(self, reason: str) -> None:
            super().__init__(reason)
            self.reason = reason

    class ConfigFlow:
        def __init_subclass__(cls, domain: str | None = None, **kwargs: Any) -> None:
            super().__init_subclass__(**kwargs)
            cls.domain = domain

        hass: Any = None
        _unique_id: str | None = None
        _configured_ids: set[str] = set()

        async def async_set_unique_id(self, unique_id: str) -> None:
            self._unique_id = unique_id

        def _abort_if_unique_id_configured(self) -> None:
            if self._unique_id in self._configured_ids:
                raise AbortFlow("already_configured")

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
            }

        def async_create_entry(
            self,
            *,
            title: str,
            data: dict[str, Any],
            options: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "create_entry",
                "title": title,
                "data": data,
                "options": options or {},
            }

        def async_update_reload_and_abort(
            self,
            entry: ConfigEntry,
            *,
            title: str | None = None,
            data: dict[str, Any] | None = None,
            data_updates: dict[str, Any] | None = None,
            options: dict[str, Any] | None = None,
            reason: str | None = None,
        ) -> dict[str, Any]:
            if title is not None:
                entry.title = title
            if data is not None:
                entry.data = dict(data)
            if data_updates is not None:
                entry.data = {**entry.data, **data_updates}
            if options is not None:
                entry.options = dict(options)
            return {
                "type": "abort",
                "reason": reason or "reconfigure_successful",
                "entry": entry,
            }

    class OptionsFlow:
        hass: Any = None
        config_entry: Any = None

        def async_show_form(
            self,
            *,
            step_id: str,
            data_schema: Any = None,
            errors: dict[str, str] | None = None,
        ) -> dict[str, Any]:
            return {
                "type": "form",
                "step_id": step_id,
                "data_schema": data_schema,
                "errors": errors or {},
            }

        def async_create_entry(
            self,
            *,
            data: dict[str, Any],
            title: str = "",
        ) -> dict[str, Any]:
            return {"type": "create_entry", "title": title, "data": data}

    ha_ce.ConfigEntry = ConfigEntry  # type: ignore[attr-defined]
    ha_ce.ConfigFlow = ConfigFlow  # type: ignore[attr-defined]
    ha_ce.OptionsFlow = OptionsFlow  # type: ignore[attr-defined]
    ha_ce.FlowResult = dict[str, Any]  # type: ignore[attr-defined]
    ha_ce.AbortFlow = AbortFlow  # type: ignore[attr-defined]
    modules["homeassistant.config_entries"] = ha_ce
    ha.config_entries = ha_ce  # type: ignore[attr-defined]

    # homeassistant.helpers.*
    ha_helpers = types.ModuleType("homeassistant.helpers")
    modules["homeassistant.helpers"] = ha_helpers

    ha_aiohttp = types.ModuleType("homeassistant.helpers.aiohttp_client")
    ha_aiohttp.async_get_clientsession = lambda hass: MagicMock(name="clientsession")  # type: ignore[attr-defined]
    modules["homeassistant.helpers.aiohttp_client"] = ha_aiohttp

    ha_selector = types.ModuleType("homeassistant.helpers.selector")
    ha_selector.selector = lambda cfg: cfg  # type: ignore[attr-defined]
    modules["homeassistant.helpers.selector"] = ha_selector

    ha_devreg = types.ModuleType("homeassistant.helpers.device_registry")

    class DeviceEntry:
        def __init__(self, model: str | None = None, hw_version: str | None = None) -> None:
            self.model = model
            self.hw_version = hw_version

    ha_devreg.DeviceEntry = DeviceEntry  # type: ignore[attr-defined]
    modules["homeassistant.helpers.device_registry"] = ha_devreg

    ha_coord = types.ModuleType("homeassistant.helpers.update_coordinator")

    class UpdateFailed(Exception):
        pass

    class _CoordMeta(type):
        def __getitem__(cls, _item: Any) -> type:
            return cls

    class DataUpdateCoordinator(metaclass=_CoordMeta):
        def __init__(
            self,
            hass: Any,
            logger: Any,
            *,
            name: str,
            config_entry: Any = None,
            update_interval: timedelta | None = None,
            always_update: bool = True,
        ) -> None:
            self.hass = hass
            self.logger = logger
            self.name = name
            self.config_entry = config_entry
            self.update_interval = update_interval
            self.always_update = always_update
            self.data: Any = None

        async def async_config_entry_first_refresh(self) -> None:
            await self._async_setup()
            self.data = await self._async_update_data()

        async def _async_setup(self) -> None:
            pass

        async def _async_update_data(self) -> Any:
            return None

    ha_coord.DataUpdateCoordinator = DataUpdateCoordinator  # type: ignore[attr-defined]
    ha_coord.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
    modules["homeassistant.helpers.update_coordinator"] = ha_coord

    # homeassistant.components.diagnostics
    ha_comp = types.ModuleType("homeassistant.components")
    modules["homeassistant.components"] = ha_comp
    ha_diag = types.ModuleType("homeassistant.components.diagnostics")

    def async_redact_data(data: Any, to_redact: Any) -> Any:
        if isinstance(data, dict):
            return {
                k: ("**REDACTED**" if k in to_redact else async_redact_data(v, to_redact))
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [async_redact_data(item, to_redact) for item in data]
        return data

    ha_diag.async_redact_data = async_redact_data  # type: ignore[attr-defined]
    modules["homeassistant.components.diagnostics"] = ha_diag

    return modules


class _StubbedHAEnvironment:
    """Context manager installing HA stubs and cleaning up sys.modules afterward."""

    _TARGET_MODULES = (
        "custom_components.dess_monitor",
        "custom_components.dess_monitor.coordinators.base",
        "custom_components.dess_monitor.coordinators.coordinator",
        "custom_components.dess_monitor.coordinators.direct_coordinator",
        "custom_components.dess_monitor.hub",
        "custom_components.dess_monitor.config_flow",
        "custom_components.dess_monitor.diagnostics",
    )

    def __init__(self) -> None:
        self._saved: dict[str, types.ModuleType | None] = {}

    def __enter__(self) -> _StubbedHAEnvironment:
        stubs = _build_ha_stubs()
        for name in (*stubs.keys(), *self._TARGET_MODULES):
            self._saved[name] = sys.modules.get(name)
        for name, mod in stubs.items():
            sys.modules[name] = mod
        for name in self._TARGET_MODULES:
            sys.modules.pop(name, None)
        return self

    def __exit__(self, *_exc: object) -> None:
        for name, original in self._saved.items():
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original


class TestConstants(unittest.TestCase):
    """Verify shared cross-layer constants in const.py."""

    def test_contract_constants(self) -> None:
        self.assertEqual(const.DOMAIN, "dess_monitor")
        self.assertEqual(const.CONF_USERNAME, "username")
        self.assertEqual(const.CONF_PASSWORD_HASH, "password_hash")
        self.assertEqual(const.CONF_DEVICES, "devices")
        self.assertEqual(const.CONF_DYNAMIC_SETTINGS, "dynamic_settings")
        self.assertEqual(const.CONF_RAW_SENSORS, "raw_sensors")
        self.assertEqual(const.CONF_DIRECT_REQUEST_PROTOCOL, "direct_request_protocol")
        self.assertEqual(const.DEFAULT_MAIN_SCAN_INTERVAL, 60)
        self.assertEqual(const.DEFAULT_DIRECT_SCAN_INTERVAL, 10)
        self.assertEqual(const.DYNAMIC_SETTING_CACHE_TTL, 300)
        self.assertEqual(const.TOKEN_REFRESH_MARGIN_SECONDS, 3600)
        self.assertEqual(const.DEVICE_STATUS_OFFLINE, 1)
        self.assertEqual(const.EXTRA_CTRL_VALUE_IDS, ("bat_eybond_ctrl_75",))


class TestUtil(unittest.TestCase):
    """Test pure-Python helpers in util.py."""

    def test_resolve_number_with_unit_valid_inputs(self) -> None:
        self.assertEqual(util.resolve_number_with_unit("53.3V"), 53.3)
        self.assertEqual(util.resolve_number_with_unit(" -12.5 W (1)"), -12.5)
        self.assertEqual(util.resolve_number_with_unit("100%"), 100.0)
        self.assertEqual(util.resolve_number_with_unit("0"), 0.0)
        self.assertEqual(util.resolve_number_with_unit("49.74 Hz"), 49.74)
        self.assertEqual(util.resolve_number_with_unit(42), 42.0)
        self.assertEqual(util.resolve_number_with_unit(3.5), 3.5)

    def test_resolve_number_with_unit_non_numeric_and_edge_cases(self) -> None:
        self.assertIsNone(util.resolve_number_with_unit(None))
        self.assertIs(util.resolve_number_with_unit(True), True)
        self.assertIs(util.resolve_number_with_unit(False), False)
        self.assertEqual(util.resolve_number_with_unit("Utility"), "Utility")
        self.assertEqual(util.resolve_number_with_unit("2025-12-05"), "2025-12-05")
        self.assertEqual(util.resolve_number_with_unit("12:30:00"), "12:30:00")
        self.assertEqual(util.resolve_number_with_unit("1.2.3"), "1.2.3")
        self.assertEqual(util.resolve_number_with_unit("10/20"), "10/20")
        self.assertEqual(util.resolve_number_with_unit(""), "")

    def test_filter_active_devices(self) -> None:
        devices = [
            {"pn": "PN1", "uid": "UID1", "status": 0},
            {"pn": "PN2", "uid": "UID2", "status": 1},  # offline
            {"pn": "PN3", "uid": "UID3", "status": 2},
        ]
        self.assertEqual(
            [d["pn"] for d in util.filter_active_devices(devices)],
            ["PN1", "PN3"],
        )
        self.assertEqual(
            [d["pn"] for d in util.filter_active_devices(devices, ["PN1"])],
            ["PN1"],
        )
        # Matches by uid as well as pn
        self.assertEqual(
            [d["pn"] for d in util.filter_active_devices(devices, ["UID3"])],
            ["PN3"],
        )
        # Offline device excluded even if listed
        self.assertEqual(
            util.filter_active_devices(devices, ["PN2"]),
            [],
        )


class TestCoreWithStubbedHA(unittest.TestCase):
    """Test coordinators, auth session, hub, __init__, config_flow, and diagnostics."""

    def setUp(self) -> None:
        self._env = _StubbedHAEnvironment()
        self._env.__enter__()

        from homeassistant.config_entries import ConfigEntry
        from homeassistant.exceptions import ConfigEntryAuthFailed
        from homeassistant.helpers.device_registry import DeviceEntry
        from homeassistant.helpers.update_coordinator import UpdateFailed

        self.ConfigEntry = ConfigEntry
        self.ConfigEntryAuthFailed = ConfigEntryAuthFailed
        self.DeviceEntry = DeviceEntry
        self.UpdateFailed = UpdateFailed

        self.integration = importlib.import_module("custom_components.dess_monitor")
        self.base_mod = importlib.import_module(
            "custom_components.dess_monitor.coordinators.base"
        )
        self.main_coord_mod = importlib.import_module(
            "custom_components.dess_monitor.coordinators.coordinator"
        )
        self.direct_coord_mod = importlib.import_module(
            "custom_components.dess_monitor.coordinators.direct_coordinator"
        )
        self.hub_mod = importlib.import_module("custom_components.dess_monitor.hub")
        self.config_flow_mod = importlib.import_module(
            "custom_components.dess_monitor.config_flow"
        )
        self.diag_mod = importlib.import_module(
            "custom_components.dess_monitor.diagnostics"
        )
        self.api_exc = importlib.import_module(
            "custom_components.dess_monitor.api.exceptions"
        )

    def tearDown(self) -> None:
        self._env.__exit__(None, None, None)

    def _make_entry(
        self,
        *,
        data: dict[str, Any] | None = None,
        options: dict[str, Any] | None = None,
    ) -> Any:
        return self.ConfigEntry(
            entry_id="entry_123",
            title="user@example.com",
            data=data
            if data is not None
            else {
                const.CONF_USERNAME: "user@example.com",
                const.CONF_PASSWORD_HASH: "sha1hash",
            },
            options=options if options is not None else {},
        )

    # ---- DessAuthSession & safe_call ----

    def test_auth_session_token_expiry_math(self) -> None:
        entry = self._make_entry()
        client = MagicMock()
        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)

        self.assertFalse(session.is_auth_valid(now=1000))

        session.auth = {"token": "t1", "secret": "s1", "expire": 604800}
        session.auth_issued_at = 1000

        # Fresh token MUST be valid (regression test for inverted sign bug)
        self.assertTrue(session.is_auth_valid(now=1000))
        self.assertTrue(session.is_auth_valid(now=1000 + 604800 - 3601))
        # Within 3600s refresh margin -> invalid (triggers refresh)
        self.assertFalse(session.is_auth_valid(now=1000 + 604800 - 3600))
        # Past expiry -> invalid
        self.assertFalse(session.is_auth_valid(now=1000 + 604800 + 10))

    def test_auth_session_caches_token_and_serializes_concurrent_auth(self) -> None:
        entry = self._make_entry()
        client = MagicMock()

        async def _slow_auth(username: str, pw_hash: str) -> dict[str, Any]:
            await asyncio.sleep(0.01)
            return {"token": "tok", "secret": "sec", "expire": 604800}

        client.auth_user = AsyncMock(side_effect=_slow_auth)
        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)

        async def _run() -> None:
            res1, res2 = await asyncio.gather(
                session.async_ensure_auth(),
                session.async_ensure_auth(),
            )
            self.assertEqual(res1["token"], "tok")
            self.assertEqual(res2["token"], "tok")
            # Second call waited on lock and reused cached valid token
            self.assertEqual(client.auth_user.await_count, 1)

            # Subsequent call also reuses valid token
            await session.async_ensure_auth()
            self.assertEqual(client.auth_user.await_count, 1)

        asyncio.run(_run())

    def test_auth_session_retries_once_on_auth_invalidate(self) -> None:
        entry = self._make_entry()
        client = MagicMock()
        tokens = iter(
            [
                {"token": "tok1", "secret": "sec1", "expire": 604800},
                {"token": "tok2", "secret": "sec2", "expire": 604800},
            ]
        )
        client.auth_user = AsyncMock(side_effect=lambda u, p: next(tokens))
        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)

        seen_tokens: list[str] = []

        async def _flaky_api(token: str, secret: str) -> str:
            seen_tokens.append(token)
            if token == "tok1":
                raise self.api_exc.AuthInvalidateError("expired")
            return f"ok:{token}"

        result = asyncio.run(session.async_call_with_auth(_flaky_api))
        self.assertEqual(result, "ok:tok2")
        self.assertEqual(seen_tokens, ["tok1", "tok2"])
        self.assertEqual(client.auth_user.await_count, 2)

    def test_auth_session_self_heals_err_sign_and_deduplicates_concurrent_refresh(self) -> None:
        entry = self._make_entry()
        client = MagicMock()
        auth_count = 0

        async def _auth(_u: str, _p: str) -> dict[str, Any]:
            nonlocal auth_count
            auth_count += 1
            await asyncio.sleep(0.01)
            return {
                "token": f"tok{auth_count}",
                "secret": f"sec{auth_count}",
                "expire": 604800,
            }

        client.auth_user = AsyncMock(side_effect=_auth)
        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)

        async def _call_err_sign(token: str, _secret: str) -> str:
            if token == "tok1":
                raise self.api_exc.AuthInvalidateError(
                    "Error 4 while creating auth api request: ERR_SIGN",
                    err_code=4,
                    desc="ERR_SIGN",
                )
            return f"healed:{token}"

        async def _run_concurrent() -> tuple[str, str]:
            # Initial auth -> tok1
            await session.async_ensure_auth()
            self.assertEqual(auth_count, 1)
            # Two concurrent callers both fail with ERR_SIGN on tok1;
            # only ONE re-auth (tok2) should occur instead of two conflicting logins.
            return await asyncio.gather(
                session.async_call_with_auth(_call_err_sign),
                session.async_call_with_auth(_call_err_sign),
            )

        res1, res2 = asyncio.run(_run_concurrent())
        self.assertEqual((res1, res2), ("healed:tok2", "healed:tok2"))
        self.assertEqual(auth_count, 2)

        # Persistent ERR_SIGN must NOT loop infinitely: retries once then propagates.
        async def _always_err_sign(_token: str, _secret: str) -> str:
            raise self.api_exc.AuthInvalidateError(
                "ERR_SIGN", err_code=4, desc="ERR_SIGN"
            )

        with self.assertRaises(self.api_exc.AuthInvalidateError):
            asyncio.run(session.async_call_with_auth(_always_err_sign))
        self.assertEqual(auth_count, 3)

    def test_concurrent_execute_update_retries_deduplicate_reauth(self) -> None:
        entry = self._make_entry()
        client = MagicMock()
        auth_count = 0

        async def _auth(_u: str, _p: str) -> dict[str, Any]:
            nonlocal auth_count
            auth_count += 1
            await asyncio.sleep(0.01)
            return {
                "token": f"T{auth_count}",
                "secret": f"S{auth_count}",
                "expire": 604800,
            }

        client.auth_user = AsyncMock(side_effect=_auth)
        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)
        main_coord = self.main_coord_mod.MainCoordinator(
            MagicMock(), entry, session=session
        )
        direct_coord = self.direct_coord_mod.DirectCoordinator(
            MagicMock(), entry, session=session
        )

        # Simulate MainCoordinator failing slightly before DirectCoordinator while
        # both started with T1: DirectCoordinator must reuse T2 rather than forcing T3.
        async def _main_fetch() -> str:
            token = session.auth["token"]
            if token == "T1":
                raise self.api_exc.AuthInvalidateError("ERR_SIGN", err_code=4)
            return f"main:{token}"

        async def _direct_fetch() -> str:
            token = session.auth["token"]
            if token == "T1":
                await asyncio.sleep(0.03)
                raise self.api_exc.AuthInvalidateError("ERR_SIGN", err_code=4)
            return f"direct:{token}"

        async def _run() -> tuple[str, str]:
            await session.async_ensure_auth()
            self.assertEqual(session.auth["token"], "T1")
            return await asyncio.gather(
                main_coord._async_execute_update(5, _main_fetch),
                direct_coord._async_execute_update(5, _direct_fetch),
            )

        res_main, res_direct = asyncio.run(_run())
        self.assertEqual((res_main, res_direct), ("main:T2", "direct:T2"))
        self.assertEqual(auth_count, 2)

    def test_safe_call_re_raises_auth_invalidate_and_cancelled(self) -> None:
        async def _raise_auth() -> None:
            raise self.api_exc.AuthInvalidateError("expired")

        async def _raise_cancel() -> None:
            raise asyncio.CancelledError()

        async def _raise_value() -> None:
            raise ValueError("bad payload")

        async def _run() -> None:
            with self.assertRaises(self.api_exc.AuthInvalidateError):
                await self.base_mod.safe_call(_raise_auth(), default={})

            with self.assertRaises(asyncio.CancelledError):
                await self.base_mod.safe_call(_raise_cancel(), default={})

            res = await self.base_mod.safe_call(_raise_value(), default="fallback")
            self.assertEqual(res, "fallback")

        asyncio.run(_run())

    # ---- Coordinators ----

    def test_coordinators_have_no_shared_class_level_devices(self) -> None:
        entry1 = self._make_entry()
        entry2 = self._make_entry()
        c1 = self.main_coord_mod.MainCoordinator(
            MagicMock(), entry1, session=MagicMock()
        )
        c2 = self.main_coord_mod.MainCoordinator(
            MagicMock(), entry2, session=MagicMock()
        )
        c1.devices.append({"pn": "A"})
        self.assertEqual(c2.devices, [])

        d1 = self.direct_coord_mod.DirectCoordinator(
            MagicMock(), entry1, session=MagicMock()
        )
        d2 = self.direct_coord_mod.DirectCoordinator(
            MagicMock(), entry2, session=MagicMock()
        )
        d1.devices.append({"pn": "B"})
        self.assertEqual(d2.devices, [])

    def test_main_coordinator_update_and_auth_retry(self) -> None:
        entry = self._make_entry(options={const.CONF_DEVICES: ["PN1"]})
        client = MagicMock()
        auth_calls = 0

        async def _auth(_u: str, _p: str) -> dict[str, Any]:
            nonlocal auth_calls
            auth_calls += 1
            return {"token": f"t{auth_calls}", "secret": f"s{auth_calls}", "expire": 604800}

        client.auth_user = AsyncMock(side_effect=_auth)
        client.get_devices = AsyncMock(
            return_value=[
                {"pn": "PN1", "uid": "U1", "devalias": "Inv1", "devcode": 2376, "status": 0},
                {"pn": "PN2", "uid": "U2", "devalias": "Inv2", "devcode": 2376, "status": 1},
            ]
        )
        first_call = {"fail": True}

        async def _last_data(token: str, secret: str, device: dict[str, Any]) -> dict[str, Any]:
            if first_call["fail"]:
                first_call["fail"] = False
                raise self.api_exc.AuthInvalidateError("token invalidated")
            return {
                "pars": {
                    "sys": [
                        {"id": "sy_eybond_read_49", "par": "Output priority", "val": "SBU"}
                    ]
                }
            }

        client.get_device_last_data = AsyncMock(side_effect=_last_data)
        client.get_device_energy_flow = AsyncMock(return_value={"pv": 500})
        client.get_device_pars = AsyncMock(return_value={"par": []})
        client.get_device_ctrl_fields = AsyncMock(
            return_value={"field": [{"id": "bat_eybond_ctrl_75", "name": "Test"}]}
        )
        client.get_device_ctrl_value = AsyncMock(return_value={"val": "42"})

        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)
        coord = self.main_coord_mod.MainCoordinator(MagicMock(), entry, session=session)

        with patch.object(
            self.main_coord_mod,
            "get_inverter_output_priority",
            new=AsyncMock(return_value=None),
        ):
            data = asyncio.run(coord._async_update_data())

        # Retried after AuthInvalidateError instead of returning None!
        self.assertEqual(auth_calls, 2)
        self.assertIn("PN1", data)
        self.assertEqual(data["PN1"]["device_extra"]["output_priority"], "SBU")
        self.assertEqual(
            data["PN1"]["device_extra"]["ctrl_values"],
            {"bat_eybond_ctrl_75": "42"},
        )
        self.assertEqual(data["PN1"]["energy_flow"], {"pv": 500})

    def test_main_coordinator_maps_errors_to_ha_exceptions(self) -> None:
        entry = self._make_entry()
        client = MagicMock()
        client.auth_user = AsyncMock(
            side_effect=self.api_exc.DessAuthError("bad creds")
        )
        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)
        coord = self.main_coord_mod.MainCoordinator(MagicMock(), entry, session=session)

        with self.assertRaises(self.ConfigEntryAuthFailed):
            asyncio.run(coord._async_update_data())

        client.auth_user = AsyncMock(side_effect=TimeoutError("timed out"))
        with self.assertRaises(self.UpdateFailed):
            asyncio.run(coord._async_update_data())

    def test_direct_coordinator_disabled_does_not_poll_or_call_api(self) -> None:
        entry = self._make_entry(options={const.CONF_DIRECT_REQUEST_PROTOCOL: False})
        client = MagicMock()
        client.auth_user = AsyncMock()
        client.get_devices = AsyncMock()
        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)
        coord = self.direct_coord_mod.DirectCoordinator(
            MagicMock(), entry, session=session
        )

        self.assertFalse(coord.is_enabled)
        self.assertIsNone(coord.update_interval)
        asyncio.run(coord.async_config_entry_first_refresh())
        self.assertIsNone(coord.data)
        client.auth_user.assert_not_awaited()
        client.get_devices.assert_not_awaited()

    def test_direct_coordinator_enabled_isolates_command_errors(self) -> None:
        entry = self._make_entry(options={const.CONF_DIRECT_REQUEST_PROTOCOL: True})
        client = MagicMock()
        client.auth_user = AsyncMock(
            return_value={"token": "t", "secret": "s", "expire": 604800}
        )
        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)
        session.devices = [{"pn": "PN1", "devalias": "Inv1", "status": 0}]
        coord = self.direct_coord_mod.DirectCoordinator(
            MagicMock(), entry, session=session
        )

        self.assertTrue(coord.is_enabled)
        self.assertEqual(coord.update_interval, timedelta(seconds=10))

        async def _fake_direct(
            token: str,
            secret: str,
            device: dict[str, Any],
            cmd: str,
            *,
            session: Any = None,
        ) -> Any:
            if cmd == "QPIGS2":
                raise RuntimeError("unsupported command")
            return {"cmd": cmd}

        with patch.object(
            self.direct_coord_mod,
            "get_direct_data",
            new=AsyncMock(side_effect=_fake_direct),
        ):
            data = asyncio.run(coord._async_update_data())

        self.assertEqual(
            data,
            {"PN1": {"qpigs": {"cmd": "QPIGS"}, "qpigs2": None, "qpiri": {"cmd": "QPIRI"}}},
        )

    def test_base_coordinator_control_delegation_methods(self) -> None:
        entry = self._make_entry()
        client = MagicMock()
        client._session = MagicMock(name="http_session")
        client.auth_user = AsyncMock(
            return_value={"token": "tok", "secret": "sec", "expire": 604800}
        )
        client.get_device_ctrl_value = AsyncMock(return_value={"val": "50"})
        client.set_ctrl_device_param = AsyncMock(return_value={"ok": True})

        session = self.base_mod.DessAuthSession(MagicMock(), entry, client=client)
        coord = self.main_coord_mod.MainCoordinator(MagicMock(), entry, session=session)
        device = {"pn": "PN1", "devcode": 2376}

        val = asyncio.run(coord.async_get_ctrl_value(device, "param_1"))
        self.assertEqual(val, {"val": "50"})
        client.get_device_ctrl_value.assert_awaited_once_with(
            "tok", "sec", device, "param_1"
        )

        res = asyncio.run(coord.async_set_ctrl_param(device, "param_1", 55))
        self.assertEqual(res, {"ok": True})
        client.set_ctrl_device_param.assert_awaited_once_with(
            "tok", "sec", device, "param_1", "55"
        )

        with patch.object(
            self.base_mod,
            "set_inverter_output_priority",
            new=AsyncMock(return_value={"ok": True}),
        ) as mock_set_prio:
            prio_res = asyncio.run(
                coord.async_set_output_priority(device, "SBU", ctrl_fields={"field": []})
            )
            self.assertEqual(prio_res, {"ok": True})
            mock_set_prio.assert_awaited_once_with(
                "tok",
                "sec",
                device,
                "SBU",
                ctrl_fields={"field": []},
                session=client._session,
            )

    # ---- Hub & InverterDevice ----

    def test_hub_init_idempotent_and_inverter_online_bool(self) -> None:
        coord = MagicMock()
        coord.devices = [{"pn": "PN1", "devalias": "Main Inverter"}]
        coord.data = None
        hub = self.hub_mod.Hub(MagicMock(), "Alice", coord, direct_coordinator=None)

        self.assertEqual(hub.hub_id, "alice")
        self.assertEqual(hub.manufacturer, "DESS Monitor")

        asyncio.run(hub.init())
        asyncio.run(hub.init())  # idempotent: must not duplicate items
        self.assertEqual(len(hub.items), 1)

        inv = hub.items[0]
        self.assertEqual(inv.inverter_id, "PN1")
        self.assertEqual(inv.firmware_version, "0.0.1")
        self.assertIs(inv.online, False)

        coord.data = {"PN1": {}}
        self.assertIs(inv.online, True)

        coord.data = {"OTHER": {}}
        self.assertIs(inv.online, False)

    # ---- __init__.py migration & setup ----

    def test_migrate_data_to_options_and_no_double_refresh(self) -> None:
        hass = MagicMock()
        hass.config_entries = MagicMock()
        hass.config_entries.async_forward_entry_setups = AsyncMock()
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)

        def _update_entry(entry: Any, *, data: dict[str, Any], options: dict[str, Any]) -> None:
            entry.data = data
            entry.options = options

        hass.config_entries.async_update_entry = MagicMock(side_effect=_update_entry)

        entry = self._make_entry(
            data={
                const.CONF_USERNAME: "alice",
                const.CONF_PASSWORD_HASH: "hash",
                const.CONF_DEVICES: ["PN1"],
                const.CONF_DYNAMIC_SETTINGS: True,
                const.CONF_RAW_SENSORS: False,
                const.CONF_DIRECT_REQUEST_PROTOCOL: False,
            },
            options={},
        )

        main_first = AsyncMock()
        main_refresh = AsyncMock()
        direct_first = AsyncMock()
        direct_refresh = AsyncMock()

        def _fake_main(h: Any, e: Any, session: Any = None) -> MagicMock:
            m = MagicMock()
            m.devices = [{"pn": "PN1", "devalias": "Inv1"}]
            m.async_config_entry_first_refresh = main_first
            m.async_refresh = main_refresh
            return m

        def _fake_direct(h: Any, e: Any, session: Any = None) -> MagicMock:
            d = MagicMock()
            d.async_config_entry_first_refresh = direct_first
            d.async_refresh = direct_refresh
            return d

        with (
            patch.object(self.integration, "MainCoordinator", side_effect=_fake_main),
            patch.object(self.integration, "DirectCoordinator", side_effect=_fake_direct),
        ):
            ok = asyncio.run(self.integration.async_setup_entry(hass, entry))

        self.assertTrue(ok)
        self.assertEqual(
            entry.data,
            {const.CONF_USERNAME: "alice", const.CONF_PASSWORD_HASH: "hash"},
        )
        self.assertEqual(
            entry.options,
            {
                const.CONF_DEVICES: ["PN1"],
                const.CONF_DYNAMIC_SETTINGS: True,
                const.CONF_RAW_SENSORS: False,
                const.CONF_DIRECT_REQUEST_PROTOCOL: False,
            },
        )
        main_first.assert_awaited_once()
        direct_first.assert_awaited_once()
        # No redundant second refresh after platform setup
        main_refresh.assert_not_awaited()
        direct_refresh.assert_not_awaited()
        self.assertIsNotNone(self.integration.async_unload_entry.__doc__)

    # ---- Diagnostics ----

    def test_diagnostics_redacts_pii_and_handles_missing_data(self) -> None:
        entry = self._make_entry(
            data={
                const.CONF_USERNAME: "secret_user@example.com",
                const.CONF_PASSWORD_HASH: "supersecret",
            },
            options={
                const.CONF_DEVICES: ["PN_SECRET_1"],
                const.CONF_DYNAMIC_SETTINGS: True,
                const.CONF_RAW_SENSORS: False,
                const.CONF_DIRECT_REQUEST_PROTOCOL: True,
            },
        )
        diag = asyncio.run(
            self.diag_mod.async_get_config_entry_diagnostics(MagicMock(), entry)
        )
        ce = diag["config_entry"]
        self.assertEqual(ce["title"], "**REDACTED**")
        self.assertEqual(ce["data"][const.CONF_USERNAME], "**REDACTED**")
        self.assertEqual(ce["data"][const.CONF_PASSWORD_HASH], "**REDACTED**")
        self.assertEqual(ce["options"][const.CONF_DEVICES], "**REDACTED**")
        self.assertIs(ce["options"][const.CONF_DYNAMIC_SETTINGS], True)

        # Device diagnostics with coordinator.data = None must NOT crash
        hub = MagicMock()
        hub.coordinator.data = None
        hub.direct_coordinator = None
        entry.runtime_data = hub
        device = self.DeviceEntry(model="PN_SECRET_1", hw_version="2376")
        dev_diag = asyncio.run(
            self.diag_mod.async_get_device_diagnostics(MagicMock(), entry, device)
        )
        self.assertEqual(dev_diag["device"]["data"], {})
        self.assertEqual(dev_diag["device"]["direct_data"], {})

        # Device diagnostics redacts PII in both data and direct_data
        hub.coordinator.data = {
            "PN_SECRET_1": {
                "pn": "PN_SECRET_1",
                "sn": "SN_999",
                "uid": "UID_999",
                "devalias": "Home",
                "power": 1200,
            }
        }
        hub.direct_coordinator = MagicMock()
        hub.direct_coordinator.data = {
            "PN_SECRET_1": {"sn": "DIRECT_SN", "battery_voltage": 53.3}
        }
        dev_diag2 = asyncio.run(
            self.diag_mod.async_get_device_diagnostics(MagicMock(), entry, device)
        )
        self.assertEqual(dev_diag2["device"]["data"]["pn"], "**REDACTED**")
        self.assertEqual(dev_diag2["device"]["data"]["uid"], "**REDACTED**")
        self.assertEqual(dev_diag2["device"]["data"]["power"], 1200)
        self.assertEqual(dev_diag2["device"]["direct_data"]["sn"], "**REDACTED**")
        self.assertEqual(dev_diag2["device"]["direct_data"]["battery_voltage"], 53.3)

    # ---- ConfigFlow & OptionsFlow ----

    def test_config_flow_no_deprecated_connection_class_and_options_split(self) -> None:
        self.assertFalse(hasattr(self.config_flow_mod.ConfigFlow, "CONNECTION_CLASS"))

        flow = self.config_flow_mod.ConfigFlow()
        flow.hass = MagicMock()
        flow._configured_ids = set()

        fake_client = MagicMock()
        fake_client.auth_user = AsyncMock(
            return_value={"token": "t", "secret": "s", "expire": 604800}
        )
        fake_client.get_devices = AsyncMock(
            return_value=[
                {"pn": "PN1", "devalias": "Inv1", "devcode": 2376, "status": 0},
                {"pn": "PN2", "devalias": "Off", "devcode": 2376, "status": 1},
            ]
        )

        with patch.object(self.config_flow_mod, "DessApiClient", return_value=fake_client):
            step1 = asyncio.run(
                flow.async_step_user(
                    {
                        const.CONF_USERNAME: "Alice@Example.com",
                        const.CONF_PASSWORD: "pw",
                        const.CONF_DYNAMIC_SETTINGS: True,
                        const.CONF_RAW_SENSORS: False,
                        const.CONF_DIRECT_REQUEST_PROTOCOL: True,
                    }
                )
            )
            self.assertEqual(step1["type"], "form")
            self.assertEqual(step1["step_id"], "select_devices")
            self.assertEqual(flow._unique_id, "alice@example.com")
            self.assertEqual([d["pn"] for d in flow._devices], ["PN1"])

            # Empty selection returns validation error instead of silent no-op
            empty_res = asyncio.run(
                flow.async_step_select_devices({const.CONF_DEVICES: []})
            )
            self.assertEqual(empty_res["type"], "form")
            self.assertIn(const.CONF_DEVICES, empty_res["errors"])

            # Valid selection splits credentials (data) and settings (options)
            created = asyncio.run(
                flow.async_step_select_devices({const.CONF_DEVICES: ["PN1"]})
            )
            self.assertEqual(created["type"], "create_entry")
            self.assertIn(const.CONF_USERNAME, created["data"])
            self.assertIn(const.CONF_PASSWORD_HASH, created["data"])
            self.assertNotIn(const.CONF_DEVICES, created["data"])
            self.assertEqual(created["options"][const.CONF_DEVICES], ["PN1"])
            self.assertIs(created["options"][const.CONF_DYNAMIC_SETTINGS], True)

    def test_config_flow_distinguishes_auth_vs_connect_errors(self) -> None:
        flow = self.config_flow_mod.ConfigFlow()
        flow.hass = MagicMock()

        client_auth_err = MagicMock()
        client_auth_err.auth_user = AsyncMock(
            side_effect=self.api_exc.DessAuthError("wrong password")
        )
        with patch.object(
            self.config_flow_mod, "DessApiClient", return_value=client_auth_err
        ):
            res = asyncio.run(
                flow.async_step_user(
                    {const.CONF_USERNAME: "u", const.CONF_PASSWORD: "bad"}
                )
            )
            self.assertEqual(res["errors"], {const.CONF_USERNAME: "invalid_auth"})

        client_net_err = MagicMock()
        client_net_err.auth_user = AsyncMock(side_effect=TimeoutError("timeout"))
        with patch.object(
            self.config_flow_mod, "DessApiClient", return_value=client_net_err
        ):
            res2 = asyncio.run(
                flow.async_step_user(
                    {const.CONF_USERNAME: "u", const.CONF_PASSWORD: "pw"}
                )
            )
            self.assertEqual(res2["errors"], {"base": "cannot_connect"})

    def test_options_flow_handles_api_failure_gracefully(self) -> None:
        entry = self._make_entry(options={const.CONF_DEVICES: ["PN_SAVED"]})
        opt_flow = self.config_flow_mod.ConfigFlow.async_get_options_flow(entry)
        opt_flow.hass = MagicMock()
        opt_flow.config_entry = entry

        failing_client = MagicMock()
        failing_client.auth_user = AsyncMock(side_effect=TimeoutError("offline"))
        with patch.object(
            self.config_flow_mod, "DessApiClient", return_value=failing_client
        ):
            res = asyncio.run(opt_flow.async_step_init())

        self.assertEqual(res["type"], "form")
        self.assertEqual(res["errors"], {"base": "cannot_connect"})
        self.assertEqual([d["pn"] for d in opt_flow._devices], ["PN_SAVED"])

    def test_config_flow_reauth_updates_existing_entry_preserving_options(self) -> None:
        original_options = {
            const.CONF_DEVICES: ["PN1", "PN2"],
            const.CONF_DYNAMIC_SETTINGS: True,
            const.CONF_RAW_SENSORS: True,
            const.CONF_DIRECT_REQUEST_PROTOCOL: True,
        }
        entry = self._make_entry(
            data={
                const.CONF_USERNAME: "old_user@example.com",
                const.CONF_PASSWORD_HASH: "old_hash",
            },
            options=dict(original_options),
        )
        flow = self.config_flow_mod.ConfigFlow()
        flow.hass = MagicMock()
        flow._get_reauth_entry = lambda: entry  # type: ignore[attr-defined]

        # Step 1: initiation shows reauth_confirm form with pre-filled username
        step1 = asyncio.run(flow.async_step_reauth(entry.data))
        self.assertEqual(step1["type"], "form")
        self.assertEqual(step1["step_id"], "reauth_confirm")
        username_marker = next(
            k for k in step1["data_schema"].schema if k == const.CONF_USERNAME
        )
        self.assertEqual(username_marker.default, "old_user@example.com")

        # Step 2: wrong password returns form error without modifying entry
        bad_client = MagicMock()
        bad_client.auth_user = AsyncMock(
            side_effect=self.api_exc.DessAuthError("bad password")
        )
        with patch.object(self.config_flow_mod, "DessApiClient", return_value=bad_client):
            err_res = asyncio.run(
                flow.async_step_reauth_confirm(
                    {
                        const.CONF_USERNAME: "old_user@example.com",
                        const.CONF_PASSWORD: "wrong",
                    }
                )
            )
        self.assertEqual(err_res["type"], "form")
        self.assertEqual(err_res["errors"], {const.CONF_USERNAME: "invalid_auth"})
        self.assertEqual(entry.data[const.CONF_PASSWORD_HASH], "old_hash")

        # Step 3: valid password updates same entry in place and preserves options
        ok_client = MagicMock()
        ok_client.auth_user = AsyncMock(
            return_value={"token": "new_t", "secret": "new_s", "expire": 604800}
        )
        ok_client.get_devices = AsyncMock(return_value=[])
        with patch.object(self.config_flow_mod, "DessApiClient", return_value=ok_client):
            res = asyncio.run(
                flow.async_step_reauth_confirm(
                    {
                        const.CONF_USERNAME: "old_user@example.com",
                        const.CONF_PASSWORD: "new_password",
                    }
                )
            )

        self.assertEqual(res["type"], "abort")
        self.assertEqual(res["reason"], "reauth_successful")
        self.assertEqual(entry.data[const.CONF_USERNAME], "old_user@example.com")
        self.assertNotEqual(entry.data[const.CONF_PASSWORD_HASH], "old_hash")
        self.assertEqual(entry.options, original_options)

    def test_config_flow_reconfigure_updates_existing_entry_preserving_options(self) -> None:
        original_options = {
            const.CONF_DEVICES: ["PN1"],
            const.CONF_DYNAMIC_SETTINGS: False,
            const.CONF_RAW_SENSORS: True,
            const.CONF_DIRECT_REQUEST_PROTOCOL: False,
        }
        entry = self._make_entry(
            data={
                const.CONF_USERNAME: "old_user@example.com",
                const.CONF_PASSWORD_HASH: "old_hash",
            },
            options=dict(original_options),
        )
        flow = self.config_flow_mod.ConfigFlow()
        flow.hass = MagicMock()
        flow._get_reconfigure_entry = lambda: entry  # type: ignore[attr-defined]

        # Initial form pre-fills username
        form = asyncio.run(flow.async_step_reconfigure())
        self.assertEqual(form["type"], "form")
        self.assertEqual(form["step_id"], "reconfigure")
        username_marker = next(
            k for k in form["data_schema"].schema if k == const.CONF_USERNAME
        )
        self.assertEqual(username_marker.default, "old_user@example.com")

        # Network error shows cannot_connect
        net_client = MagicMock()
        net_client.auth_user = AsyncMock(side_effect=TimeoutError("timeout"))
        with patch.object(self.config_flow_mod, "DessApiClient", return_value=net_client):
            net_res = asyncio.run(
                flow.async_step_reconfigure(
                    {
                        const.CONF_USERNAME: "new_user@example.com",
                        const.CONF_PASSWORD: "pw",
                    }
                )
            )
        self.assertEqual(net_res["type"], "form")
        self.assertEqual(net_res["errors"], {"base": "cannot_connect"})

        # Valid submission updates title + credentials on the same entry and keeps options
        ok_client = MagicMock()
        ok_client.auth_user = AsyncMock(
            return_value={"token": "t", "secret": "s", "expire": 604800}
        )
        ok_client.get_devices = AsyncMock(return_value=[])
        with patch.object(self.config_flow_mod, "DessApiClient", return_value=ok_client):
            done = asyncio.run(
                flow.async_step_reconfigure(
                    {
                        const.CONF_USERNAME: "new_user@example.com",
                        const.CONF_PASSWORD: "new_password",
                    }
                )
            )

        self.assertEqual(done["type"], "abort")
        self.assertEqual(done["reason"], "reconfigure_successful")
        self.assertEqual(entry.title, "new_user@example.com")
        self.assertEqual(entry.data[const.CONF_USERNAME], "new_user@example.com")
        self.assertNotEqual(entry.data[const.CONF_PASSWORD_HASH], "old_hash")
        self.assertEqual(entry.options, original_options)

    def test_translation_files_contain_all_flow_error_keys(self) -> None:
        base = Path(PROJECT_ROOT) / "custom_components" / "dess_monitor"
        required_config_errors = {
            "cannot_connect",
            "invalid_auth",
            "no_devices_selected",
            "unknown",
        }
        required_options_errors = {
            "cannot_connect",
            "invalid_auth",
            "unknown",
        }
        required_config_steps = {"user", "reauth_confirm", "reconfigure"}
        required_config_aborts = {
            "already_configured",
            "reauth_successful",
            "reconfigure_successful",
        }
        for rel_path in ("strings.json", "translations/en.json"):
            payload = json.loads((base / rel_path).read_text(encoding="utf-8"))
            self.assertTrue(
                required_config_errors.issubset(payload.get("config", {}).get("error", {})),
                f"Missing config.error keys in {rel_path}",
            )
            self.assertTrue(
                required_options_errors.issubset(payload.get("options", {}).get("error", {})),
                f"Missing options.error keys in {rel_path}",
            )
            self.assertTrue(
                required_config_steps.issubset(payload.get("config", {}).get("step", {})),
                f"Missing config.step keys in {rel_path}",
            )
            self.assertTrue(
                required_config_aborts.issubset(payload.get("config", {}).get("abort", {})),
                f"Missing config.abort keys in {rel_path}",
            )

    def test_manifest_metadata(self) -> None:
        manifest_path = (
            Path(PROJECT_ROOT) / "custom_components" / "dess_monitor" / "manifest.json"
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["domain"], const.DOMAIN)
        self.assertEqual(manifest["iot_class"], "cloud_polling")
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+")
        self.assertIs(manifest["config_flow"], True)


if __name__ == "__main__":
    unittest.main()
