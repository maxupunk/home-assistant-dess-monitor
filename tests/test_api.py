"""Unit tests for the DESS Monitor API, direct commands, helpers, and resolvers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any
import unittest
import urllib.parse

from custom_components.dess_monitor import api as api_facade
from custom_components.dess_monitor.api import helpers as api_helpers
from custom_components.dess_monitor.api.client import (
    AUTH_INVALIDATE_ERR_CODE,
    AUTH_INVALIDATE_ERR_CODES,
    DessApiClient,
    extract_device_identity,
    generate_params_signature,
    generate_signature,
)
from custom_components.dess_monitor.api.commands.direct_commands import (
    COMMAND_DECODERS,
    OperatingMode,
    _calculate_pi30_crc16,
    decode_ascii_response,
    decode_direct_response,
    decode_qbeqi,
    decode_qflag,
    decode_qid,
    decode_qmn,
    decode_qmod,
    decode_qpigs,
    decode_qpigs2,
    decode_qpiri,
    decode_qvfw,
    get_command_hex,
    get_command_name_by_hex,
)
from custom_components.dess_monitor.api.exceptions import (
    AuthInvalidateError,
    DessApiError,
    DessAuthError,
    DessRequestError,
)
from custom_components.dess_monitor.api.output_priority import (
    derive_output_priority_options,
    get_inverter_output_priority,
    get_output_priority_items,
    normalize_output_priority_label,
    resolve_output_priority_fallback,
    set_inverter_output_priority,
)
from custom_components.dess_monitor.api.query import (
    find_ctrl_field_id,
    resolve_param,
    safe_float,
)
from custom_components.dess_monitor.api.resolvers import data_resolvers as dr
from custom_components.dess_monitor.api.resolvers.data_keys_map import SENSOR_KEYS_MAP

FIXTURES_DIR = Path(__file__).resolve().parent / "devcodes"
ENDPOINT_DUMPS_DIR = Path(__file__).resolve().parents[1] / "endpoint_dumps"


def _load_fixture(devcode: str, *parts: str) -> dict[str, Any]:
    path = FIXTURES_DIR.joinpath(devcode, *parts)
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def _load_device_bundle(devcode: str, subdir: str | None = None) -> dict[str, Any]:
    prefix = (subdir,) if subdir else ()
    last_data = _load_fixture(devcode, *prefix, "querySPDeviceLastData.json")["dat"]
    energy_flow = _load_fixture(devcode, *prefix, "webQueryDeviceEnergyFlowEs.json")["dat"]
    pars = _load_fixture(devcode, *prefix, "queryDeviceParsEs.json")["dat"]
    ctrl = _load_fixture(devcode, "queryDeviceCtrlField.json")["dat"]
    return {
        "last_data": last_data,
        "energy_flow": energy_flow,
        "pars": pars,
        "ctrl_fields": ctrl.get("field", []),
        "ctrl_fields_raw": ctrl,
        "device_extra": {
            "output_priority": resolve_output_priority_fallback(last_data, ctrl),
            "ctrl_values": {},
        },
    }


class _FakeResponse:
    def __init__(self, payload: Any, status: int = 200, json_error: Exception | None = None) -> None:
        self.status = status
        self._payload = payload
        self._json_error = json_error
        self.entered = False
        self.exited = False

    async def __aenter__(self) -> _FakeResponse:
        self.entered = True
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.exited = True
        return False

    async def json(self) -> Any:
        if self._json_error is not None:
            raise self._json_error
        return self._payload


class _FakeSession:
    def __init__(self, responses: list[_FakeResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.returned_responses: list[_FakeResponse] = []

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.calls.append((url, kwargs))
        resp = self._responses.pop(0)
        self.returned_responses.append(resp)
        return resp


class TestExceptionsAndQuery(unittest.TestCase):
    def test_exception_hierarchy(self) -> None:
        err = AuthInvalidateError("expired", err_code=10, desc="token expired")
        self.assertIsInstance(err, DessAuthError)
        self.assertIsInstance(err, DessApiError)
        self.assertIsInstance(err, Exception)
        self.assertEqual(err.err_code, 10)
        self.assertEqual(err.desc, "token expired")

        req_err = DessRequestError("boom", err_code=500, desc="server")
        self.assertIsInstance(req_err, DessApiError)
        self.assertNotIsInstance(req_err, DessAuthError)

    def test_resolve_param_and_or_case_and_root_keys(self) -> None:
        nested = {
            "first": [{"id": "PV_1", "val": "100"}],
            "second": [{"id": "pv_1", "val": "200"}, {"par": "Grid", "val": "50"}],
        }
        self.assertEqual(
            resolve_param(nested, {"id": "pv_1"}, case_insensitive=True),
            {"id": "PV_1", "val": "100"},
        )
        self.assertEqual(
            resolve_param(
                nested,
                [{"id": "missing"}, {"par": "grid"}],
                case_insensitive=True,
            ),
            {"par": "Grid", "val": "50"},
        )
        all_matches = resolve_param(
            nested,
            {"id": "pv_1"},
            case_insensitive=True,
            find_all=True,
        )
        self.assertEqual(len(all_matches), 2)
        first_only = resolve_param(
            nested,
            {"id": "pv_1"},
            case_insensitive=True,
            root_keys=["first", "second"],
        )
        self.assertEqual(first_only["val"], "100")
        self.assertEqual(resolve_param(nested, [], default="fallback"), "fallback")

    def test_safe_float(self) -> None:
        self.assertEqual(safe_float("12.5"), 12.5)
        self.assertEqual(safe_float(7), 7.0)
        self.assertEqual(safe_float(None, default=-1.0), -1.0)
        self.assertEqual(safe_float("bad", default=3.5), 3.5)

    def test_find_ctrl_field_id(self) -> None:
        ctrl = {
            "field": [
                {"id": "ctrl_a", "name": "Some Name", "par": "Some Par"},
            ]
        }
        self.assertEqual(find_ctrl_field_id(ctrl, ["ctrl_a"]), "ctrl_a")
        self.assertEqual(find_ctrl_field_id(ctrl, ["some name"]), "ctrl_a")
        self.assertEqual(find_ctrl_field_id(ctrl, ["some par"]), "ctrl_a")
        self.assertIsNone(find_ctrl_field_id(ctrl, ["nope"]))


class TestDessApiClient(unittest.IsolatedAsyncioTestCase):
    DEVICE = {"devaddr": "1", "devcode": 2376, "pn": "PN123", "sn": "SN456"}

    def test_signature_and_device_identity(self) -> None:
        params = {"action": "webQueryDeviceEs", "usr": "a@b.com"}
        qs = urllib.parse.urlencode(params, doseq=False, safe="@")
        expected = hashlib.sha1(f"12345secTok&{qs}".encode()).hexdigest()
        self.assertEqual(generate_signature(12345, "sec", "Tok", params), expected)

        signed = generate_params_signature("Tok", "sec", params, salt=12345)
        self.assertEqual(signed["sign"], expected)
        self.assertEqual(signed["salt"], 12345)
        self.assertEqual(signed["token"], "Tok")

        self.assertEqual(extract_device_identity(self.DEVICE), self.DEVICE)
        with self.assertRaises(DessRequestError):
            extract_device_identity({"pn": "PN123"})

    async def test_auth_user_success_and_failure(self) -> None:
        ok_resp = _FakeResponse(
            {
                "err": 0,
                "dat": {
                    "token": "tok",
                    "secret": "sec",
                    "expire": 86400,
                    "uid": 42,
                    "usr": "alice",
                },
            }
        )
        session = _FakeSession([ok_resp])
        client = DessApiClient(session=session)
        auth = await client.auth_user("alice", "deadbeef")
        self.assertEqual(auth["token"], "tok")
        self.assertTrue(ok_resp.entered and ok_resp.exited)
        self.assertIn("/public/?", session.calls[0][0])

        fail_session = _FakeSession([_FakeResponse({"err": 12, "desc": "bad password"})])
        with self.assertRaises(DessAuthError) as ctx:
            await DessApiClient(session=fail_session).auth_user("alice", "bad")
        self.assertEqual(ctx.exception.err_code, 12)

        # Cloud-side login failures must be retryable, not a reauth trigger.
        for code, desc in (
            (1, "ERR_FAIL(往ppr写入用户数据失败，response为null)"),
            (6000, "BPPE-API调用失败"),
        ):
            transient = _FakeSession([_FakeResponse({"err": code, "desc": desc})])
            with self.assertRaises(DessApiError) as tctx:
                await DessApiClient(session=transient).auth_user("alice", "x")
            self.assertNotIsInstance(tctx.exception, DessAuthError)
            self.assertEqual(tctx.exception.err_code, code)

    async def test_err_10_raises_auth_invalidate_even_when_raise_error_false(self) -> None:
        session = _FakeSession([_FakeResponse({"err": 10, "desc": "token expired"})])
        client = DessApiClient(session=session)
        with self.assertRaises(AuthInvalidateError) as ctx:
            await client.get_device_ctrl_value("t", "s", self.DEVICE, "bse_eybond_ctrl_49")
        self.assertEqual(ctx.exception.err_code, 10)
        self.assertEqual(ctx.exception.desc, "token expired")

    async def test_err_4_err_sign_raises_auth_invalidate_for_raise_error_true_and_false(self) -> None:
        self.assertEqual(AUTH_INVALIDATE_ERR_CODE, 10)
        self.assertEqual(AUTH_INVALIDATE_ERR_CODES, frozenset({4, 10}))

        # raise_error=True (e.g. get_devices)
        session_true = _FakeSession([_FakeResponse({"err": 4, "desc": "ERR_SIGN"})])
        client_true = DessApiClient(session=session_true)
        with self.assertRaises(AuthInvalidateError) as ctx_true:
            await client_true.get_devices("t", "s")
        self.assertEqual(ctx_true.exception.err_code, 4)
        self.assertEqual(ctx_true.exception.desc, "ERR_SIGN")

        # raise_error=False (e.g. get_device_ctrl_value & explicit create_auth_api_request)
        session_false = _FakeSession(
            [
                _FakeResponse({"err": 4, "desc": "ERR_SIGN"}),
                _FakeResponse({"err": 4, "desc": "ERR_SIGN"}),
            ]
        )
        client_false = DessApiClient(session=session_false)
        with self.assertRaises(AuthInvalidateError) as ctx_ctrl:
            await client_false.get_device_ctrl_value("t", "s", self.DEVICE, "bse_eybond_ctrl_49")
        self.assertEqual(ctx_ctrl.exception.err_code, 4)
        self.assertEqual(ctx_ctrl.exception.desc, "ERR_SIGN")

        with self.assertRaises(AuthInvalidateError) as ctx_req:
            await client_false.create_auth_api_request(
                "t", "s", {"action": "webQueryDeviceEs"}, raise_error=False
            )
        self.assertEqual(ctx_req.exception.err_code, 4)
        self.assertEqual(ctx_req.exception.desc, "ERR_SIGN")

    async def test_non_auth_err_returns_body_for_ctrl_value(self) -> None:
        session = _FakeSession([_FakeResponse({"err": 258, "desc": "unsupported"})])
        client = DessApiClient(session=session)
        res = await client.get_device_ctrl_value("t", "s", self.DEVICE, "bse_eybond_ctrl_49")
        self.assertEqual(res, {"err": 258, "desc": "unsupported"})

    async def test_http_and_malformed_json_errors(self) -> None:
        http_session = _FakeSession([_FakeResponse({}, status=502)])
        with self.assertRaises(DessRequestError):
            await DessApiClient(session=http_session).get_devices("t", "s")

        bad_json_session = _FakeSession([_FakeResponse(None, json_error=ValueError("invalid json"))])
        with self.assertRaises(DessRequestError):
            await DessApiClient(session=bad_json_session).get_devices("t", "s")

        bad_shape_session = _FakeSession([_FakeResponse(["not-a-dict"])])
        with self.assertRaises(DessRequestError):
            await DessApiClient(session=bad_shape_session).get_devices("t", "s")

    async def test_facade_and_endpoints(self) -> None:
        responses = [
            _FakeResponse({"err": 0, "dat": {"device": [self.DEVICE]}}),
            _FakeResponse({"err": 0, "dat": {"flow": 1}}),
            _FakeResponse({"err": 0, "dat": {"pars": {}}}),
            _FakeResponse({"err": 0, "dat": {"parameter": []}}),
            _FakeResponse({"err": 0, "dat": {"field": []}}),
            _FakeResponse({"err": 0, "dat": {"ok": True}}),
            _FakeResponse({"err": 0, "dat": {"dat": "28 30"}}),
            _FakeResponse({"err": 0, "dat": {"remote": True}}),
        ]
        session = _FakeSession(responses)
        self.assertEqual(await api_facade.get_devices("t", "s", session=session), [self.DEVICE])
        self.assertEqual(
            await api_facade.get_device_energy_flow("t", "s", self.DEVICE, session=session),
            {"flow": 1},
        )
        self.assertEqual(
            await api_facade.get_device_last_data("t", "s", self.DEVICE, session=session),
            {"pars": {}},
        )
        self.assertEqual(
            await api_facade.get_device_pars("t", "s", self.DEVICE, session=session),
            {"parameter": []},
        )
        self.assertEqual(
            await api_facade.get_device_ctrl_fields("t", "s", self.DEVICE, session=session),
            {"field": []},
        )
        self.assertEqual(
            await api_facade.set_ctrl_device_param("t", "s", self.DEVICE, "id1", "2", session=session),
            {"ok": True},
        )
        self.assertEqual(
            await api_facade.send_device_direct_command("t", "s", self.DEVICE, "51 4D", session=session),
            {"dat": "28 30"},
        )
        self.assertEqual(
            await api_facade.create_auth_api_remote_request("t", "s", {"action": "x"}, session=session),
            {"remote": True},
        )
        self.assertIn("/remote/?", session.calls[-1][0])
        self.assertTrue(all(r.entered and r.exited for r in session.returned_responses))


class TestOutputPriorityAndHelpers(unittest.IsolatedAsyncioTestCase):
    def test_normalize_and_derive_options_for_all_devcodes(self) -> None:
        self.assertEqual(normalize_output_priority_label("Utility First"), "Utility")
        self.assertEqual(normalize_output_priority_label("SOL"), "Solar")
        self.assertEqual(normalize_output_priority_label("sbu first"), "SBU")
        self.assertIsNone(normalize_output_priority_label(None))
        self.assertIsNone(normalize_output_priority_label("   "))

        for devcode, expected_id in (
            ("2341", "los_output_source_priority"),
            ("2376", "bse_eybond_ctrl_49"),
            ("2428", "bse_output_source_priority"),
        ):
            ctrl = _load_fixture(devcode, "queryDeviceCtrlField.json")["dat"]
            param_id, items = get_output_priority_items(ctrl)
            self.assertEqual(param_id, expected_id)
            self.assertGreater(len(items), 0)
            options = derive_output_priority_options(ctrl, int(devcode))
            self.assertEqual(options, ["Utility", "Solar", "SBU", "SUB"])

        self.assertEqual(
            derive_output_priority_options(None, devcode=2376),
            ["Utility", "Solar", "SBU", "SUB", "SUF"],
        )
        self.assertEqual(
            derive_output_priority_options(None, devcode=2341),
            ["Utility", "Solar", "SBU", "SUB"],
        )

    def test_resolve_output_priority_fallback_shapes(self) -> None:
        last_data = _load_fixture("2376", "querySPDeviceLastData.json")["dat"]
        self.assertEqual(resolve_output_priority_fallback(last_data), "Utility")
        self.assertEqual(resolve_output_priority_fallback(last_data["pars"]), "Utility")
        self.assertIsNone(resolve_output_priority_fallback(None))

    async def test_set_output_priority_propagates_auth_and_request_errors(self) -> None:
        ctrl = _load_fixture("2376", "queryDeviceCtrlField.json")["dat"]

        async def _raise_auth(*_args: Any) -> Any:
            raise AuthInvalidateError("expired", err_code=10)

        with self.assertRaises(AuthInvalidateError):
            await set_inverter_output_priority(
                "t",
                "s",
                {"devcode": 2376},
                "SUB",
                ctrl_fields=ctrl,
                set_ctrl_fn=_raise_auth,
            )

        async def _raise_req(*_args: Any) -> Any:
            raise DessRequestError("network down")

        with self.assertRaises(DessRequestError):
            await set_inverter_output_priority(
                "t",
                "s",
                {"devcode": 2376},
                "SUB",
                ctrl_fields=ctrl,
                set_ctrl_fn=_raise_req,
            )

    async def test_set_and_get_output_priority_fallbacks(self) -> None:
        recorded: list[tuple[str, str]] = []

        async def _fake_set(_t: str, _s: str, _d: Any, param_id: str, val: str) -> dict[str, bool]:
            recorded.append((param_id, val))
            return {"ok": True}

        await set_inverter_output_priority("t", "s", {"devcode": 2341}, "SBU", set_ctrl_fn=_fake_set)
        await set_inverter_output_priority("t", "s", {"devcode": 2428}, "Solar", set_ctrl_fn=_fake_set)
        await set_inverter_output_priority("t", "s", {"devcode": 2376}, "SUF", set_ctrl_fn=_fake_set)
        res_unknown = await set_inverter_output_priority(
            "t", "s", {"devcode": 9999}, "Solar", set_ctrl_fn=_fake_set
        )
        self.assertIsNone(res_unknown)
        self.assertEqual(
            recorded,
            [
                ("los_output_source_priority", "2"),
                ("bse_output_source_priority", "12337"),
                ("bse_eybond_ctrl_49", "4"),
            ],
        )

        ctrl = _load_fixture("2376", "queryDeviceCtrlField.json")["dat"]

        async def _fake_get(_t: str, _s: str, _d: Any, _param_id: str) -> dict[str, Any]:
            return {"val": "3.0"}

        self.assertEqual(
            await get_inverter_output_priority("t", "s", ctrl, {"devcode": 2376}, get_ctrl_fn=_fake_get),
            "SUB",
        )

    def test_sensor_lookup_entry_and_ctrl_values(self) -> None:
        data = {
            "pars": [
                {"par": "Grid Power", "val": "10", "status": 0},
                {"par": "Grid Power", "val": "250", "status": 1, "unit": "W"},
            ],
            "device_extra": {"ctrl_values": {"bat_eybond_ctrl_75": "1"}},
        }
        self.assertEqual(
            api_helpers.get_sensor_value_simple_entry("grid_in_power", data),
            ("Grid Power", "250", "W"),
        )
        self.assertEqual(api_helpers.get_sensor_value_simple("charge_priority", data), "1")

    async def test_get_direct_data(self) -> None:
        original_send = api_helpers.send_device_direct_command
        try:
            async def _fake_send(_t: str, _s: str, _d: Any, cmd_hex: str) -> dict[str, Any]:
                self.assertEqual(cmd_hex, get_command_hex("QMOD"))
                return {"dat": "28 4C"}

            api_helpers.send_device_direct_command = _fake_send
            res = await api_helpers.get_direct_data("t", "s", {"devcode": 2376}, "QMOD")
            self.assertEqual(res, {"operating_mode": OperatingMode.Line})

            with self.assertRaises(ValueError):
                await api_helpers.get_direct_data("t", "s", {"devcode": 2376}, "NO_SUCH_CMD")

            async def _fake_send_missing(_t: str, _s: str, _d: Any, _cmd_hex: str) -> dict[str, Any]:
                return {}

            api_helpers.send_device_direct_command = _fake_send_missing
            err_res = await api_helpers.get_direct_data("t", "s", {"devcode": 2376}, "QMOD")
            self.assertIn("error", err_res)
        finally:
            api_helpers.send_device_direct_command = original_send


class TestDirectCommands(unittest.TestCase):
    def test_decode_ascii_response_strips_valid_pi30_crc_including_printable_ascii(self) -> None:
        real_qpigs = (
            "28 32 33 31 2E 38 20 35 30 2E 30 20 32 33 31 2E 38 20 35 30 2E 30 "
            "20 30 31 31 35 20 30 30 31 36 20 30 30 32 20 34 30 38 20 32 37 2E "
            "30 30 20 30 31 32 20 30 39 35 20 30 30 33 30 20 30 30 30 30 20 30 "
            "30 30 2E 30 20 30 30 2E 30 30 20 30 30 30 30 30 20 30 30 30 31 30 "
            "31 30 31 20 30 30 20 30 30 20 30 30 30 30 31 20 30 31 30 9E CA 0D"
        )
        decoded = decode_qpigs(decode_ascii_response(real_qpigs))
        self.assertEqual(decoded["grid_voltage"], "231.8")
        self.assertEqual(decoded["battery_capacity"], "095")
        self.assertEqual(decoded["device_status_bits_b10_b8"], "010")

        # Construct a payload whose PI30 CRC16 happens to be printable ASCII bytes,
        # verifying they do not corrupt the final token.
        payload = b"(10.5 20.0 300"
        crc = _calculate_pi30_crc16(payload)
        frame = payload + crc + b"\r"
        hex_frame = " ".join(f"{b:02X}" for b in frame)
        self.assertEqual(decode_ascii_response(hex_frame), "10.5 20.0 300")

        # Synthetic hex without CRC must NOT lose trailing payload characters.
        raw_no_crc = " ".join(f"{b:02X}" for b in b"(230.0 50.0")
        self.assertEqual(decode_ascii_response(raw_no_crc), "230.0 50.0")

        with self.assertRaises(ValueError):
            decode_ascii_response("ZZ GG")

    def test_decoders_and_edge_cases(self) -> None:
        self.assertEqual(decode_qpigs2("1.2 120.5 4.3"), {
            "pv_current": "1.2",
            "pv_voltage": "120.5",
            "pv_daily_energy": "4.3",
        })
        qpiri_tokens = ["0"] * 28
        qpiri_tokens[12] = "3"  # LIB
        qpiri_tokens[15] = "1"  # UPS
        qpiri_tokens[16] = "2"  # SBU
        qpiri_tokens[17] = "3"  # OnlySolar
        qpiri_tokens[21] = "2"  # Standalone
        qpiri = decode_qpiri(" ".join(qpiri_tokens))
        self.assertEqual(qpiri["battery_type"], "LIB")
        self.assertEqual(qpiri["ac_input_voltage_range"], "UPS")
        self.assertEqual(qpiri["output_source_priority"], "SBU")
        self.assertEqual(qpiri["charger_source_priority"], "OnlySolar")
        self.assertEqual(qpiri["parallel_mode"], "Standalone")

        self.assertEqual(decode_qmod("L"), {"operating_mode": OperatingMode.Line})
        self.assertEqual(decode_qmod("X"), {"operating_mode": "Unknown"})
        self.assertEqual(decode_qmod(""), {"operating_mode": "Unknown"})
        self.assertEqual(decode_qmn("VMIII"), {"Model": "VMIII"})
        self.assertEqual(decode_qid("123456"), {"Device ID": "123456"})
        self.assertEqual(decode_qflag("Eakxy"), {"Enabled/Disabled Flags": "Eakxy"})
        self.assertEqual(decode_qvfw("VERFW:00072.01"), {"Firmware Version": "00072.01"})
        self.assertEqual(decode_qbeqi("1 60 30 20 58.4 0 120 0 10")["interval_days"], "30")

    def test_decode_direct_response_and_command_lookup(self) -> None:
        self.assertIn("error", decode_direct_response("QPIGS", None))
        self.assertIn("error", decode_direct_response("QPIGS", ""))
        self.assertIn("error", decode_direct_response("QPIGS", "null"))
        self.assertIn("error", decode_direct_response("QPIGS", "not-hex"))
        nak_hex = " ".join(f"{b:02X}" for b in b"(NAKss\r")
        self.assertIn("error", decode_direct_response("QPIGS", nak_hex))

        raw_hex = " ".join(f"{b:02X}" for b in b"(HELLO")
        self.assertEqual(decode_direct_response("CUSTOM", raw_hex), {"Raw": "HELLO"})
        self.assertIn("QSID", COMMAND_DECODERS)

        self.assertEqual(get_command_hex("qpigs"), "51 50 49 47 53 B7 A9 0D")
        with self.assertRaises(ValueError):
            get_command_hex("INVALID_CMD")

        self.assertEqual(
            get_command_name_by_hex("  51  50  49 47 53 B7 A9 0D "),
            "QPIGS",
        )
        self.assertIsNone(get_command_name_by_hex("00 01"))


class TestResolversAndFixtures(unittest.TestCase):
    def test_all_devcode_fixtures(self) -> None:
        # devcode 2341
        d2341 = _load_device_bundle("2341")
        self.assertEqual(dr.resolve_battery_voltage(d2341, {"devcode": 2341}), 49.4)
        self.assertEqual(dr.resolve_battery_charging_current(d2341, {"devcode": 2341}), 0.0)
        self.assertEqual(dr.resolve_battery_discharge_current(d2341, {"devcode": 2341}), 22.0)
        self.assertAlmostEqual(
            dr.resolve_battery_discharge_power(d2341, {"devcode": 2341}), 1086.8
        )
        self.assertEqual(dr.resolve_active_load_power(d2341, {"devcode": 2341}), 943.0)
        self.assertEqual(dr.resolve_active_load_percentage(d2341, {"devcode": 2341}), 16.0)
        self.assertEqual(dr.resolve_charge_priority(d2341, {"devcode": 2341}), "PV First")
        self.assertEqual(dr.resolve_battery_capacity(d2341, {"devcode": 2341}), 52.0)

        # devcode 2376 (grid/charging)
        d2376 = _load_device_bundle("2376")
        self.assertEqual(dr.resolve_battery_voltage(d2376, {"devcode": 2376}), 53.3)
        self.assertEqual(dr.resolve_battery_charging_current(d2376, {"devcode": 2376}), 9.8)
        self.assertEqual(dr.resolve_battery_discharge_current(d2376, {"devcode": 2376}), 0.0)
        self.assertEqual(dr.resolve_battery_charging_power(d2376, {"devcode": 2376}), 447.0)
        self.assertEqual(dr.resolve_active_load_percentage(d2376, {"devcode": 2376}), 3.0)
        self.assertEqual(dr.resolve_output_priority(d2376, {"devcode": 2376}), "Utility")
        self.assertEqual(
            dr.resolve_charge_priority(d2376, {"devcode": 2376}),
            "PV Is At The Same Level As Utility",
        )

        # devcode 2376 (battery_mode)
        d2376_bat = _load_device_bundle("2376", subdir="battery_mode")
        self.assertGreater(dr.resolve_battery_voltage(d2376_bat, {"devcode": 2376}), 0.0)
        self.assertEqual(dr.resolve_active_load_percentage(d2376_bat, {"devcode": 2376}), 34.0)
        self.assertEqual(dr.resolve_battery_discharge_current(d2376_bat, {"devcode": 2376}), 43.4)
        self.assertEqual(dr.resolve_battery_discharge_power(d2376_bat, {"devcode": 2376}), 2239.0)

        # devcode 2428
        d2428 = _load_device_bundle("2428")
        self.assertEqual(dr.resolve_battery_voltage(d2428, {"devcode": 2428}), 27.2)
        self.assertEqual(dr.resolve_battery_charging_current(d2428, {"devcode": 2428}), 2.0)
        self.assertAlmostEqual(
            dr.resolve_battery_charging_power(d2428, {"devcode": 2428}), 54.4
        )
        self.assertEqual(dr.resolve_active_load_percentage(d2428, {"devcode": 2428}), 5.0)
        self.assertEqual(dr.resolve_pv_power(d2428, {"devcode": 2428}), 2.0)
        self.assertEqual(dr.resolve_battery_capacity(d2428, {"devcode": 2428}), 100.0)

    def test_endpoint_dumps_q0048062245666_resolvers(self) -> None:
        last_data = json.loads(
            (ENDPOINT_DUMPS_DIR / "1766779973251__querySPDeviceLastData.json").read_text(
                encoding="utf-8"
            )
        )["dat"]
        pars = json.loads(
            (ENDPOINT_DUMPS_DIR / "1766779975584__queryDeviceParsEs.json").read_text(
                encoding="utf-8"
            )
        )["dat"]
        energy_flow = json.loads(
            (ENDPOINT_DUMPS_DIR / "1766779971949__webQueryDeviceEnergyFlowEs.json").read_text(
                encoding="utf-8"
            )
        )["dat"]
        data = {
            "last_data": last_data,
            "energy_flow": energy_flow,
            "pars": pars,
            "device_extra": {
                "output_priority": resolve_output_priority_fallback(last_data),
                "ctrl_values": {},
            },
        }
        device_data = {"devcode": 2376}

        self.assertEqual(dr.resolve_active_load_percentage(data, device_data), 13.0)
        self.assertEqual(dr.resolve_active_load_power(data, device_data), 669.0)
        self.assertEqual(dr.resolve_grid_in_power(data, device_data), 1262.0)
        self.assertEqual(dr.resolve_battery_voltage(data, device_data), 50.1)
        self.assertEqual(dr.resolve_battery_capacity(data, device_data), 90.0)
        self.assertEqual(dr.resolve_battery_charging_current(data, device_data), 9.8)
        self.assertEqual(dr.resolve_battery_charging_power(data, device_data), 420.0)
        self.assertEqual(dr.resolve_battery_discharge_current(data, device_data), 0.0)
        self.assertEqual(dr.resolve_battery_discharge_power(data, device_data), 0.0)
        self.assertEqual(dr.resolve_grid_input_voltage(data, device_data), "222.9")
        self.assertEqual(dr.resolve_grid_output_voltage(data, device_data), "223.6")
        self.assertEqual(dr.resolve_grid_frequency(data, device_data), "60.01")
        self.assertEqual(dr.resolve_pv_voltage(data, device_data), "28.6")
        self.assertEqual(dr.resolve_pv_power(data, device_data), 0.0)
        self.assertEqual(dr.resolve_dc_module_temperature(data, device_data), "37")
        self.assertEqual(dr.resolve_inv_temperature(data, device_data), "41")
        self.assertEqual(dr.resolve_output_priority(data, device_data), "SUB")
        self.assertEqual(
            dr.resolve_charge_priority(data, device_data),
            "PV Is At The Same Level As Utility",
        )

        # Fallback without energy_flow: last_data reports W directly (must NOT multiply by 1000)
        last_only = {"last_data": last_data, "energy_flow": {}, "pars": {}}
        self.assertEqual(dr.resolve_active_load_power(last_only, device_data), 669.0)

        # Fallback without last_data: energy_flow reports grid_active_power in kW (must scale to W)
        flow_only = {"last_data": {}, "energy_flow": energy_flow, "pars": {}}
        self.assertEqual(dr.resolve_grid_in_power(flow_only, device_data), 1262.0)

    def test_resolver_edge_cases_and_safety(self) -> None:
        # resolve_output_priority must never raise on missing keys or None
        self.assertIsNone(dr.resolve_output_priority({}, None))
        self.assertIsNone(dr.resolve_output_priority({"device_extra": None}, None))
        self.assertIsNone(dr.resolve_output_priority({"device_extra": {}}, None))

        # Case-insensitive kW scaling
        kw_data = {
            "pars": [
                {"id": "pv_output_power", "val": "1.5", "unit": "KW"},
                {"id": "bt_input_power_1", "val": "0.75", "unit": "kw"},
                {"id": "battery_active_power", "val": "-0.5", "unit": "kW"},
            ]
        }
        self.assertEqual(dr.resolve_pv_power(kw_data), 1500.0)
        self.assertEqual(dr.resolve_pv2_power(kw_data), 750.0)
        self.assertEqual(dr.resolve_battery_charging_power(kw_data), 0.0)
        self.assertEqual(dr.resolve_battery_discharge_power(kw_data), 500.0)

        # Case-insensitive signed discharge current key
        signed_data = {"pars": [{"id": "BT_EYBOND_READ_29", "val": "-12.4"}]}
        self.assertEqual(dr.resolve_battery_discharge_current(signed_data), 12.4)
        positive_signed = {"pars": [{"id": "BT_EYBOND_READ_29", "val": "8.0"}]}
        self.assertEqual(dr.resolve_battery_discharge_current(positive_signed), 0.0)

        # Charge priority mappings
        self.assertEqual(
            dr.resolve_charge_priority({"pars": [{"id": "sy_eybond_read_75", "val": "0"}]}),
            "Utility First",
        )
        self.assertEqual(
            dr.resolve_charge_priority({"pars": [{"id": "sy_eybond_read_75", "val": "Solar only"}]}),
            "Only PV",
        )
        self.assertIsNone(dr.resolve_charge_priority({}))

    def test_data_keys_map_invariants_and_all_exports(self) -> None:
        # Upstream typos intentionally preserved
        self.assertIn("bt_vulk_charging_voltage", SENSOR_KEYS_MAP["battery_charging_voltage"])
        self.assertIn("DC Module Termperature", SENSOR_KEYS_MAP["dc_module_temperature"])
        self.assertIn("INV Module Termperature", SENSOR_KEYS_MAP["inv_temperature"])

        # Deduplicated grid_frequency keys (no case-only duplicate)
        lowered_freq = [k.lower() for k in SENSOR_KEYS_MAP["grid_frequency"]]
        self.assertEqual(len(lowered_freq), len(set(lowered_freq)))

        # All 21 resolvers exported
        expected_resolvers = [
            "resolve_battery_charging_current",
            "resolve_battery_charging_voltage",
            "resolve_battery_discharge_current",
            "resolve_battery_voltage",
            "resolve_battery_charging_power",
            "resolve_battery_discharge_power",
            "resolve_active_load_power",
            "resolve_active_load_percentage",
            "resolve_output_priority",
            "resolve_charge_priority",
            "resolve_grid_in_power",
            "resolve_battery_capacity",
            "resolve_grid_frequency",
            "resolve_pv_power",
            "resolve_pv2_power",
            "resolve_pv_voltage",
            "resolve_pv2_voltage",
            "resolve_grid_input_voltage",
            "resolve_grid_output_voltage",
            "resolve_dc_module_temperature",
            "resolve_inv_temperature",
        ]
        for name in expected_resolvers:
            self.assertIn(name, dr.__all__)
            self.assertTrue(callable(getattr(dr, name)))


if __name__ == "__main__":
    unittest.main()
