"""Unit tests for the DESS Monitor entities layer (sensors, numbers, selects)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
import importlib
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, MagicMock


def _build_ha_stubs() -> dict[str, types.ModuleType]:
    """Create minimal Home Assistant module stubs for offline unit testing."""
    modules: dict[str, types.ModuleType] = {}

    def make_mod(name: str, *, is_pkg: bool = False) -> types.ModuleType:
        mod = types.ModuleType(name)
        if is_pkg:
            mod.__path__ = []  # type: ignore[attr-defined]
        modules[name] = mod
        return mod

    ha = make_mod("homeassistant", is_pkg=True)
    ha_components = make_mod("homeassistant.components", is_pkg=True)
    ha_sensor = make_mod("homeassistant.components.sensor")
    ha_number = make_mod("homeassistant.components.number")
    ha_select = make_mod("homeassistant.components.select")
    ha_const = make_mod("homeassistant.const")
    ha_core = make_mod("homeassistant.core")
    ha_helpers = make_mod("homeassistant.helpers", is_pkg=True)
    ha_device_reg = make_mod("homeassistant.helpers.device_registry")
    ha_entity_plat = make_mod("homeassistant.helpers.entity_platform")
    ha_entity_reg = make_mod("homeassistant.helpers.entity_registry")
    ha_event = make_mod("homeassistant.helpers.event")
    ha_restore = make_mod("homeassistant.helpers.restore_state")
    ha_coord = make_mod("homeassistant.helpers.update_coordinator")
    ha_util = make_mod("homeassistant.util")

    # Wire parent-child attributes for `from homeassistant.helpers import entity_registry`
    ha.components = ha_components  # type: ignore[attr-defined]
    ha.const = ha_const  # type: ignore[attr-defined]
    ha.core = ha_core  # type: ignore[attr-defined]
    ha.helpers = ha_helpers  # type: ignore[attr-defined]
    ha.util = ha_util  # type: ignore[attr-defined]
    ha_helpers.entity_registry = ha_entity_reg  # type: ignore[attr-defined]
    ha_helpers.event = ha_event  # type: ignore[attr-defined]
    ha_helpers.device_registry = ha_device_reg  # type: ignore[attr-defined]
    ha_helpers.entity_platform = ha_entity_plat  # type: ignore[attr-defined]
    ha_helpers.restore_state = ha_restore  # type: ignore[attr-defined]
    ha_helpers.update_coordinator = ha_coord  # type: ignore[attr-defined]

    # Constants
    class EntityCategory(str, Enum):
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    class UnitOfPower(str, Enum):
        WATT = "W"
        KILO_WATT = "kW"

    class UnitOfElectricPotential(str, Enum):
        VOLT = "V"

    class UnitOfElectricCurrent(str, Enum):
        AMPERE = "A"

    class UnitOfFrequency(str, Enum):
        HERTZ = "Hz"

    class UnitOfTemperature(str, Enum):
        CELSIUS = "°C"

    class UnitOfEnergy(str, Enum):
        WATT_HOUR = "Wh"
        KILO_WATT_HOUR = "kWh"

    class UnitOfApparentPower(str, Enum):
        VOLT_AMPERE = "VA"

    ha_const.EntityCategory = EntityCategory  # type: ignore[attr-defined]
    ha_const.UnitOfPower = UnitOfPower  # type: ignore[attr-defined]
    ha_const.UnitOfElectricPotential = UnitOfElectricPotential  # type: ignore[attr-defined]
    ha_const.UnitOfElectricCurrent = UnitOfElectricCurrent  # type: ignore[attr-defined]
    ha_const.UnitOfFrequency = UnitOfFrequency  # type: ignore[attr-defined]
    ha_const.UnitOfTemperature = UnitOfTemperature  # type: ignore[attr-defined]
    ha_const.UnitOfEnergy = UnitOfEnergy  # type: ignore[attr-defined]
    ha_const.UnitOfApparentPower = UnitOfApparentPower  # type: ignore[attr-defined]
    ha_const.PERCENTAGE = "%"  # type: ignore[attr-defined]

    # Core
    class HomeAssistant:
        pass

    class Event:
        def __init__(self, data: dict) -> None:
            self.data = data

    class State:
        def __init__(self, state: str) -> None:
            self.state = state

    def callback(func):
        return func

    ha_core.HomeAssistant = HomeAssistant  # type: ignore[attr-defined]
    ha_core.Event = Event  # type: ignore[attr-defined]
    ha_core.State = State  # type: ignore[attr-defined]
    ha_core.callback = callback  # type: ignore[attr-defined]

    # Helpers: DeviceInfo, Entity base, CoordinatorEntity, RestoreEntity
    class DeviceInfo(dict):
        pass

    ha_device_reg.DeviceInfo = DeviceInfo  # type: ignore[attr-defined]
    ha_entity_plat.AddEntitiesCallback = object  # type: ignore[attr-defined]

    class _EntityBase:
        hass = None
        _attr_native_value = None
        _attr_options = None
        _attr_current_option = None

        def __init__(self, *args, **kwargs) -> None:
            self._write_ha_state_calls = 0
            self._on_remove_callbacks = []

        def async_write_ha_state(self) -> None:
            self._write_ha_state_calls += 1

        def async_on_remove(self, func) -> None:
            self._on_remove_callbacks.append(func)

        async def async_added_to_hass(self) -> None:
            return None

    class CoordinatorEntity(_EntityBase):
        def __init__(self, coordinator) -> None:
            super().__init__()
            self.coordinator = coordinator

        @property
        def should_poll(self) -> bool:
            return False

        @property
        def available(self) -> bool:
            return bool(getattr(self.coordinator, "last_update_success", True))

    ha_coord.CoordinatorEntity = CoordinatorEntity  # type: ignore[attr-defined]

    class RestoreEntity(_EntityBase):
        _last_state = None

        async def async_get_last_state(self):
            return self._last_state

    ha_restore.RestoreEntity = RestoreEntity  # type: ignore[attr-defined]

    # Sensor component
    class SensorDeviceClass(str, Enum):
        VOLTAGE = "voltage"
        POWER = "power"
        CURRENT = "current"
        FREQUENCY = "frequency"
        TEMPERATURE = "temperature"
        ENERGY = "energy"
        BATTERY = "battery"
        POWER_FACTOR = "power_factor"
        APPARENT_POWER = "apparent_power"
        ENUM = "enum"

    class SensorStateClass(str, Enum):
        MEASUREMENT = "measurement"
        TOTAL = "total"
        TOTAL_INCREASING = "total_increasing"

    @dataclass(frozen=True, kw_only=True)
    class SensorEntityDescription:
        key: str
        device_class: SensorDeviceClass | None = None
        native_unit_of_measurement: str | None = None
        suggested_display_precision: int | None = None
        entity_category: EntityCategory | None = None
        state_class: SensorStateClass | None = None
        options: list[str] | None = None

    class SensorEntity(_EntityBase):
        entity_description: SensorEntityDescription | None = None

        @property
        def device_class(self):
            if hasattr(self, "_attr_device_class"):
                return self._attr_device_class
            if self.entity_description is not None:
                return self.entity_description.device_class
            return None

        @property
        def native_unit_of_measurement(self):
            if hasattr(self, "_attr_native_unit_of_measurement"):
                return self._attr_native_unit_of_measurement
            if self.entity_description is not None:
                return self.entity_description.native_unit_of_measurement
            return None

        @property
        def state_class(self):
            if hasattr(self, "_attr_state_class"):
                return self._attr_state_class
            if self.entity_description is not None:
                return self.entity_description.state_class
            return None

        @property
        def entity_category(self):
            if hasattr(self, "_attr_entity_category"):
                return self._attr_entity_category
            if self.entity_description is not None:
                return self.entity_description.entity_category
            return None

        @property
        def suggested_display_precision(self):
            if hasattr(self, "_attr_suggested_display_precision"):
                return self._attr_suggested_display_precision
            if self.entity_description is not None:
                return self.entity_description.suggested_display_precision
            return None

        @property
        def options(self):
            if self._attr_options is not None:
                return self._attr_options
            if self.entity_description is not None:
                return self.entity_description.options
            return None

        @property
        def native_value(self):
            return self._attr_native_value

    class RestoreSensor(SensorEntity):
        _last_extra_data = None

        async def async_get_last_extra_data(self):
            return self._last_extra_data

    ha_sensor.SensorDeviceClass = SensorDeviceClass  # type: ignore[attr-defined]
    ha_sensor.SensorStateClass = SensorStateClass  # type: ignore[attr-defined]
    ha_sensor.SensorEntityDescription = SensorEntityDescription  # type: ignore[attr-defined]
    ha_sensor.SensorEntity = SensorEntity  # type: ignore[attr-defined]
    ha_sensor.RestoreSensor = RestoreSensor  # type: ignore[attr-defined]

    # Number component
    class NumberMode(str, Enum):
        BOX = "box"

    class NumberEntity(_EntityBase):
        @property
        def native_value(self):
            return self._attr_native_value

    ha_number.NumberMode = NumberMode  # type: ignore[attr-defined]
    ha_number.NumberEntity = NumberEntity  # type: ignore[attr-defined]

    # Select component
    class SelectEntity(_EntityBase):
        @property
        def options(self):
            return self._attr_options or []

        @property
        def current_option(self):
            return self._attr_current_option

    ha_select.SelectEntity = SelectEntity  # type: ignore[attr-defined]

    # Entity registry, event tracking, slugify
    ha_entity_reg.async_get = MagicMock()  # type: ignore[attr-defined]
    ha_event.async_track_state_change_event = MagicMock(return_value=MagicMock())  # type: ignore[attr-defined]

    def slugify(text: str) -> str:
        return "".join(ch.lower() if ch.isalnum() else "_" for ch in text).strip("_")

    ha_util.slugify = slugify  # type: ignore[attr-defined]

    return modules


class FakeClock:
    """Deterministic monotonic clock for unit tests."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeExtraData:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def as_dict(self) -> dict:
        return self._payload


class FakeHub:
    def __init__(self, coordinator, direct_coordinator=None, items=None) -> None:
        self.online = True
        self.coordinator = coordinator
        self.direct_coordinator = direct_coordinator
        self.items = items or []


class FakeInverterDevice:
    def __init__(
        self,
        hub: FakeHub,
        inverter_id: str = "INV001",
        name: str = "My Inverter",
        devcode: int = 2428,
    ) -> None:
        self.inverter_id = inverter_id
        self.name = name
        self.firmware_version = "0.0.1"
        self.online = True
        self.hub = hub
        self.device_data = {
            "pn": inverter_id,
            "sn": "SN12345",
            "devcode": devcode,
            "devaddr": 1,
        }


class FakeCoordinator:
    def __init__(self, data: dict | None = None, last_update_success: bool = True) -> None:
        self.data = data
        self.last_update_success = last_update_success
        self.async_get_ctrl_value = AsyncMock(return_value={"val": "50.0V"})
        self.async_set_ctrl_param = AsyncMock(return_value={"dat": "ok"})
        self.async_set_output_priority = AsyncMock(return_value={"dat": "ok"})
        self.async_request_refresh = AsyncMock()


# ---------------------------------------------------------------------------
# Pure-Python domain logic tests (zero HA dependencies)
# ---------------------------------------------------------------------------


class TestTrapezoidalEnergyIntegrator(unittest.TestCase):
    """Tests for pure-Python TrapezoidalEnergyIntegrator."""

    def test_trapezoidal_integration_exact_wh(self) -> None:
        from custom_components.dess_monitor.sensors.energy_integrator import (
            TrapezoidalEnergyIntegrator,
        )

        clock = FakeClock(100.0)
        integrator = TrapezoidalEnergyIntegrator(time_fn=clock)

        # First sample initializes window (0 Wh added)
        self.assertEqual(integrator.add_sample(1000.0), 0.0)

        # 30 minutes later at 2000 W -> avg 1500 W * 0.5 h = 750 Wh
        clock.advance(1800.0)
        self.assertAlmostEqual(integrator.add_sample(2000.0), 750.0)

    def test_negative_dt_and_negative_power_clamped(self) -> None:
        from custom_components.dess_monitor.sensors.energy_integrator import (
            TrapezoidalEnergyIntegrator,
        )

        clock = FakeClock(500.0)
        integrator = TrapezoidalEnergyIntegrator(initial_energy_wh=100.0, time_fn=clock)

        integrator.add_sample(500.0)
        clock.advance(-60.0)  # Backward jump must not reduce TOTAL_INCREASING
        self.assertAlmostEqual(integrator.add_sample(500.0), 100.0)

        clock.advance(3600.0)
        # Negative power clamped to 0.0 when allow_negative=False -> avg(500, 0)*1h = 250 Wh
        self.assertAlmostEqual(integrator.add_sample(-200.0), 350.0)

    def test_none_sample_resets_window_preventing_phantom_energy(self) -> None:
        from custom_components.dess_monitor.sensors.energy_integrator import (
            TrapezoidalEnergyIntegrator,
        )

        clock = FakeClock(0.0)
        integrator = TrapezoidalEnergyIntegrator(time_fn=clock)
        integrator.add_sample(1000.0)

        # Outage / None sample clears window
        clock.advance(10.0)
        self.assertAlmostEqual(integrator.add_sample(None), 0.0)

        # 5 hours later resuming at 1000 W must NOT integrate 5 hours of phantom energy
        clock.advance(18000.0)
        self.assertAlmostEqual(integrator.add_sample(1000.0), 0.0)

    def test_restore_handles_none_and_invalid_values(self) -> None:
        from custom_components.dess_monitor.sensors.energy_integrator import (
            TrapezoidalEnergyIntegrator,
        )

        integrator = TrapezoidalEnergyIntegrator()
        self.assertEqual(integrator.restore(None), 0.0)
        self.assertEqual(integrator.restore("not-a-number"), 0.0)
        self.assertEqual(integrator.restore("425.5"), 425.5)


class TestVirtualSocCalculator(unittest.TestCase):
    """Tests for pure-Python VirtualSocCalculator."""

    def test_restore_soc_syncs_accumulated_wh_regardless_of_order(self) -> None:
        from custom_components.dess_monitor.sensors.energy_integrator import (
            VirtualSocCalculator,
        )

        clock = FakeClock(0.0)
        # Case 1: restore_soc BEFORE set_capacity
        calc1 = VirtualSocCalculator(time_fn=clock)
        self.assertEqual(calc1.restore_soc(60.0), 60.0)
        calc1.set_capacity(5000.0)
        self.assertAlmostEqual(calc1.accumulated_energy_wh, 3000.0)

        # Case 2: set_capacity BEFORE restore_soc
        calc2 = VirtualSocCalculator(time_fn=clock)
        calc2.set_capacity(5000.0)
        self.assertEqual(calc2.restore_soc(80.0), 80.0)
        self.assertAlmostEqual(calc2.accumulated_energy_wh, 4000.0)

    def test_floating_voltage_none_does_not_raise_type_error(self) -> None:
        from custom_components.dess_monitor.sensors.energy_integrator import (
            VirtualSocCalculator,
        )

        clock = FakeClock(0.0)
        calc = VirtualSocCalculator(time_fn=clock)
        calc.set_capacity(5000.0)
        calc.restore_soc(50.0)

        # floating_voltage=None previously crashed with TypeError: float >= None
        soc = calc.update(
            current_power_w=500.0,
            current_voltage=52.0,
            bulk_voltage=56.0,
            floating_voltage=None,
        )
        self.assertAlmostEqual(soc, 50.0)

    def test_bulk_and_float_full_charge_thresholds(self) -> None:
        from custom_components.dess_monitor.sensors.energy_integrator import (
            VirtualSocCalculator,
        )

        clock = FakeClock(0.0)
        calc = VirtualSocCalculator(time_fn=clock)
        calc.set_capacity(2000.0)
        calc.restore_soc(50.0)

        # Discharging 1000 W for 30 min -> -500 Wh -> 500 Wh / 2000 Wh = 25%
        calc.update(-1000.0, 51.0, bulk_voltage=56.0, floating_voltage=54.0)
        clock.advance(1800.0)
        soc = calc.update(-1000.0, 50.5, bulk_voltage=56.0, floating_voltage=54.0)
        self.assertAlmostEqual(soc, 25.0)

        # Reaching floating voltage with trickle current (<= 2 * bulk) -> 100%
        clock.advance(60.0)
        soc_full = calc.update(50.0, 54.5, bulk_voltage=56.0, floating_voltage=54.0)
        self.assertEqual(soc_full, 100.0)
        self.assertEqual(calc.accumulated_energy_wh, 2000.0)

    def test_compute_battery_power_zeros_idle(self) -> None:
        from custom_components.dess_monitor.sensors.energy_integrator import (
            VirtualSocCalculator,
        )

        self.assertEqual(VirtualSocCalculator.compute_battery_power(0.0, 0.0, 52.0), 0.0)
        self.assertEqual(VirtualSocCalculator.compute_battery_power(10.0, 0.0, 52.0), 520.0)
        self.assertEqual(VirtualSocCalculator.compute_battery_power(0.0, 5.0, 50.0), -250.0)


# ---------------------------------------------------------------------------
# HA-stubbed entity & platform tests
# ---------------------------------------------------------------------------


class TestEntitiesWithHAStubs(unittest.TestCase):
    """Tests for entity base classes, sensor/number/select platforms, and unique_id invariants."""

    _saved_modules: dict[str, types.ModuleType | None] = {}
    _stubbed_keys: list[str] = []

    @classmethod
    def setUpClass(cls) -> None:
        stubs = _build_ha_stubs()
        cls._stubbed_keys = list(stubs.keys())
        cls._saved_modules = {k: sys.modules.get(k) for k in cls._stubbed_keys}
        sys.modules.update(stubs)

        # Clear any previously cached entity modules so they bind cleanly to stubs
        for mod_name in list(sys.modules):
            if mod_name.startswith("custom_components.dess_monitor.") and (
                mod_name.endswith((".entity", ".sensor", ".number", ".select"))
                or ".sensors." in mod_name
            ):
                sys.modules.pop(mod_name, None)

        cls.entity_mod = importlib.import_module("custom_components.dess_monitor.entity")
        cls.init_sensors_mod = importlib.import_module(
            "custom_components.dess_monitor.sensors.init_sensors"
        )
        cls.energy_sensors_mod = importlib.import_module(
            "custom_components.dess_monitor.sensors.energy_sensors"
        )
        cls.dynamic_sensor_mod = importlib.import_module(
            "custom_components.dess_monitor.sensors.dynamic_sensor"
        )
        cls.direct_sensor_mod = importlib.import_module(
            "custom_components.dess_monitor.sensors.direct_sensor"
        )
        cls.direct_energy_mod = importlib.import_module(
            "custom_components.dess_monitor.sensors.direct_energy_sensors"
        )
        cls.sensor_mod = importlib.import_module("custom_components.dess_monitor.sensor")
        cls.number_mod = importlib.import_module("custom_components.dess_monitor.number")
        cls.select_mod = importlib.import_module("custom_components.dess_monitor.select")

    @classmethod
    def tearDownClass(cls) -> None:
        for mod_name in list(sys.modules):
            if mod_name.startswith("custom_components.dess_monitor.") and (
                mod_name.endswith((".entity", ".sensor", ".number", ".select"))
                or ".sensors." in mod_name
            ):
                sys.modules.pop(mod_name, None)
        for key in cls._stubbed_keys:
            original = cls._saved_modules.get(key)
            if original is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = original

    def _make_device(self, data=None, direct_data=None, inverter_id="PN123", name="Inverter A"):
        coord = FakeCoordinator(data=data)
        direct_coord = FakeCoordinator(data=direct_data)
        hub = FakeHub(coord, direct_coord)
        device = FakeInverterDevice(hub, inverter_id=inverter_id, name=name)
        hub.items = [device]
        return hub, device, coord, direct_coord

    def test_build_device_info_and_base_entity_guards(self) -> None:
        hub, device, coord, _ = self._make_device(data=None)
        device.device_data["devcode"] = 2376
        device.device_data["devaddr"] = 1
        ent = self.entity_mod.DessMonitorEntity(device, coord)

        self.assertEqual(ent.device_info["identifiers"], {("dess_monitor", "PN123")})
        self.assertEqual(ent.device_info["manufacturer"], "ESS")
        self.assertEqual(ent.device_info["serial_number"], "SN12345")
        self.assertEqual(ent.device_info["hw_version"], "2376")
        self.assertIsInstance(ent.device_info["hw_version"], str)
        self.assertEqual(ent.device_info["model_id"], "1")
        self.assertIsInstance(ent.device_info["model_id"], str)
        for field in ("name", "sw_version", "model", "serial_number", "hw_version", "model_id", "manufacturer"):
            val = ent.device_info.get(field)
            self.assertTrue(val is None or isinstance(val, str), f"{field} must be str | None, got {type(val)}")
        self.assertIsNone(ent.data)
        self.assertFalse(ent.available)

        coord.data = {"PN123": {"device": {"status": 0}}}
        self.assertEqual(ent.data, {"device": {"status": 0}})
        self.assertTrue(ent.available)

        coord.last_update_success = False
        self.assertFalse(ent.available)

    def test_zero_glitch_filter_holds_last_value_until_confirmed(self) -> None:
        payload = {"PN123": {"device": {"status": 0}}}
        _, device, coord, _ = self._make_device(data=payload)
        readings = [80.0]
        desc = self.init_sensors_mod.DessSensorEntityDescription(
            key="battery_capacity_test",
            name_suffix="Battery Capacity",
            unique_suffix="battery_capacity_test",
            value_fn=lambda data, device_data: readings[0],
            zero_glitch_confirmations=3,
        )
        sensor = self.init_sensors_mod.ValueResolvingSensor(device, coord, desc)
        self.assertEqual(sensor._attr_native_value, 80.0)

        def push(value):
            readings[0] = value
            sensor._update_native_value()
            return sensor._attr_native_value

        # Transient zeros (and missing values) are ignored.
        self.assertEqual(push(0.0), 80.0)
        self.assertEqual(push(None), 80.0)
        # A valid reading resets the streak.
        self.assertEqual(push(79.0), 79.0)
        self.assertEqual(push(0.0), 79.0)
        self.assertEqual(push(0.0), 79.0)
        # Third consecutive zero is accepted as real.
        self.assertEqual(push(0.0), 0.0)
        self.assertEqual(push(0.0), 0.0)

    def test_zero_glitch_filter_enabled_for_battery_sensors_only(self) -> None:
        by_key = {
            d.key: d.zero_glitch_confirmations
            for d in self.init_sensors_mod.STATIC_SENSOR_DESCRIPTIONS
        }
        self.assertEqual(by_key["battery"], 3)
        self.assertEqual(by_key["battery_capacity"], 3)
        self.assertEqual(by_key["grid_in_power"], 0)
        self.assertEqual(by_key["battery_discharge_power"], 0)

    def test_static_sensor_unique_ids_and_no_deprecated_attrs(self) -> None:
        payload = {
            "PN123": {
                "device": {"status": 0, "energyTotal": 12.345},
                "device_extra": {"output_priority": "SBU"},
                "pars": {"parameter": []},
                "last_data": {"pars": {}},
                "energy_flow": {},
            }
        }
        _, device, coord, _ = self._make_device(data=payload)
        sensors = self.init_sensors_mod.create_init_sensors(device, coord)

        expected_unique_ids = [
            "PN123_grid_in_voltage",
            "PN123_grid_in_frequency",
            "PN123_grid_in_power",
            "PN123_pv_power",
            "PN123_pv2_power",
            "PN123_pv_total_energy",
            "PN123_pv_voltage",
            "PN123_pv2_voltage",
            "PN123_battery",
            "PN123_battery_charge_current",
            "PN123_battery_charge_power",
            "PN123_battery_discharge_current",
            "PN123_battery_discharge_power",
            "PN123_battery_capacity",
            "PN123_status",
            "PN123_output_priority",
            "PN123_inverter_out_voltage",
            "PN123_inverter_out_power",
            "PN123_inverter_dc_temperature",
            "PN123_inverter_inv_temperature",
            "PN123_inverter_load",
            "PN123_charge_priority",
        ]
        self.assertEqual([s._attr_unique_id for s in sensors], expected_unique_ids)

        for sensor in sensors:
            self.assertFalse(
                hasattr(sensor, "_attr_unit_of_measurement"),
                f"Deprecated _attr_unit_of_measurement on {sensor._attr_unique_id}",
            )
            self.assertFalse(
                hasattr(sensor, "_sensor_option_display_precision"),
                f"Private _sensor_option_display_precision on {sensor._attr_unique_id}",
            )

        status_sensor = next(s for s in sensors if s._attr_unique_id == "PN123_status")
        self.assertEqual(status_sensor.native_value, "NORMAL")
        self.assertEqual(
            status_sensor.options,
            ["NORMAL", "OFFLINE", "FAULT", "STANDBY", "WARNING"],
        )

        # Out-of-range status must not raise IndexError
        coord.data["PN123"]["device"]["status"] = 99
        status_sensor._handle_coordinator_update()
        self.assertIsNone(status_sensor.native_value)

        # State class verification: MEASUREMENT for 18 numeric telemetry sensors,
        # TOTAL for pv_total_energy, None for ENUM sensors
        sensor_state_class = sys.modules["homeassistant.components.sensor"].SensorStateClass
        for sensor in sensors:
            uid = sensor._attr_unique_id
            if uid == "PN123_pv_total_energy":
                self.assertEqual(sensor.state_class, sensor_state_class.TOTAL)
            elif uid in {"PN123_status", "PN123_output_priority", "PN123_charge_priority"}:
                self.assertIsNone(sensor.state_class)
            else:
                self.assertEqual(
                    sensor.state_class,
                    sensor_state_class.MEASUREMENT,
                    f"Expected MEASUREMENT state_class on {uid}",
                )

    def test_energy_sensor_unique_ids_and_none_restore(self) -> None:
        _, device, coord, _ = self._make_device(data={"PN123": {}})
        sensors = self.energy_sensors_mod.create_energy_sensors(device, coord)

        expected = [
            "PN123_pv_in_energy",
            "PN123_pv2_in_energy",
            "PN123_battery_in_energy",
            "PN123_battery_out_energy",
            "PN123_inverter_out_energy",
            "PN123_inverter_in_energy",
        ]
        self.assertEqual([s._attr_unique_id for s in sensors], expected)

        pv_energy = sensors[0]
        pv_energy._last_extra_data = FakeExtraData({"native_value": None})
        asyncio.run(pv_energy.async_added_to_hass())
        self.assertEqual(pv_energy.native_value, 0.0)
        self.assertTrue(pv_energy.available)

        pv_energy.update_energy_value(100.0)
        self.assertEqual(pv_energy._write_ha_state_calls, 1)

    def test_dynamic_unit_map_and_dynamic_sensors(self) -> None:
        self.assertEqual(
            set(self.dynamic_sensor_mod.DYNAMIC_UNIT_MAP.keys()),
            {"kW", "W", "A", "V", "HZ", "%"},
        )
        payload = {
            "PN123": {
                "pars": {
                    "parameter": [
                        {"par": "bt_volt", "name": "Battery Volt", "val": "51.2", "unit": "V"},
                        {"par": "ignored", "name": "Bad Unit", "val": "1", "unit": "FOO"},
                        {"par": "disabled", "name": "Disabled", "val": "10", "unit": "V", "status": 1},
                        {"par": "bc_load", "name": "Output Active Power", "val": "2.2", "unit": "kW"},
                        {"par": "bt_soc", "name": "Battery SOC", "val": "88", "unit": "%"},
                    ]
                },
                "last_data": {
                    "pars": {
                        "pv_": [
                            {"id": "pv_pow", "par": "PV Pow", "val": "120.0", "unit": "W"},
                            {"id": "pv_bad", "par": "PV Bad", "val": "N/A", "unit": "W"},
                        ],
                        "bc_": [
                            {"id": "bc_load", "par": "Output Active Power", "val": "2200", "unit": "W"},
                            {"id": "bc_pct", "par": "Load Percent", "val": "32", "unit": "%"},
                        ],
                    }
                },
            }
        }
        _, device, coord, _ = self._make_device(data=payload)
        sensors = self.dynamic_sensor_mod.create_dynamic_sensors(device, coord)
        by_uid = {s._attr_unique_id: s for s in sensors}

        # Skips bad unit, status==1, and unparseable "N/A"; prefers SP_LAST_DATA W over PARS_ES kW
        self.assertEqual(
            set(by_uid.keys()),
            {
                "PN123_raw_last_data_pv_pow",
                "PN123_raw_last_data_bc_load",
                "PN123_raw_last_data_bc_pct",
                "PN123_raw_pars_bt_volt",
                "PN123_raw_pars_bt_soc",
            },
        )
        self.assertEqual(by_uid["PN123_raw_pars_bt_volt"].native_value, 51.2)
        self.assertEqual(by_uid["PN123_raw_last_data_bc_load"].native_unit_of_measurement, "W")

        # "%" uses SensorDeviceClass.BATTERY only for battery/soc metrics, None for Load Percent
        sensor_dc = sys.modules["homeassistant.components.sensor"].SensorDeviceClass
        self.assertEqual(by_uid["PN123_raw_pars_bt_soc"].device_class, sensor_dc.BATTERY)
        self.assertIsNone(by_uid["PN123_raw_last_data_bc_pct"].device_class)
        self.assertEqual(by_uid["PN123_raw_last_data_bc_pct"].native_unit_of_measurement, "%")

        # Subsequent runtime update with "N/A" safely resolves to None without crashing
        coord.data["PN123"]["last_data"]["pars"]["pv_"][0]["val"] = "N/A"
        by_uid["PN123_raw_last_data_pv_pow"]._handle_coordinator_update()
        self.assertIsNone(by_uid["PN123_raw_last_data_pv_pow"].native_value)

        coord.data["PN123"]["last_data"]["pars"]["pv_"][0]["val"] = "350.5"
        by_uid["PN123_raw_last_data_pv_pow"]._handle_coordinator_update()
        self.assertEqual(by_uid["PN123_raw_last_data_pv_pow"].native_value, 350.5)

        sensor_state_class = sys.modules["homeassistant.components.sensor"].SensorStateClass
        for sensor in sensors:
            self.assertEqual(sensor.state_class, sensor_state_class.MEASUREMENT)

    def test_direct_and_qpiri_unique_ids_and_pv2_power(self) -> None:
        direct_payload = {
            "PN123": {
                "qpigs": {
                    "pv_charging_power": "1200",
                    "output_apparent_power": "800",
                    "battery_voltage": "52.4",
                },
                "qpigs2": {
                    "pv_current": "5.0",
                    "pv_voltage": "200.0",
                },
                "qpiri": {
                    "battery_type": "USER",
                    "rated_grid_voltage": "230.0",
                },
            }
        }
        _, device, _, direct_coord = self._make_device(direct_data=direct_payload)
        direct_sensors = self.direct_sensor_mod.create_direct_sensors(device, direct_coord)
        qpiri_sensors = self.direct_sensor_mod.generate_qpiri_sensors(device, direct_coord)

        expected_direct_ids = [
            "PN123_direct_pv_power",
            "PN123_direct_pv2_power",
            "PN123_direct_pv_voltage",
            "PN123_direct_pv2_voltage",
            "PN123_direct_pv_input_current",
            "PN123_direct_pv2_current",
            "PN123_direct_battery",
            "PN123_direct_battery_charging_current",
            "PN123_direct_battery_discharge_current",
            "PN123_direct_battery_capacity",
            "PN123_direct_inverter_out_power",
            "PN123_direct_inverter_temperature",
            "PN123_direct_grid_voltage",
            "PN123_direct_grid_freq",
            "PN123_direct_ac_output_voltage",
            "PN123_direct_ac_output_freq",
            "PN123_direct_output_apparent_power",
            "PN123_direct_load_percent",
            "PN123_direct_bus_voltage",
            "PN123_direct_scc_batt_voltage",
        ]
        self.assertEqual([s._attr_unique_id for s in direct_sensors], expected_direct_ids)
        self.assertEqual(len(qpiri_sensors), 28)

        pv2 = next(s for s in direct_sensors if s._attr_unique_id == "PN123_direct_pv2_power")
        self.assertEqual(pv2.native_value, 1000.0)

        apparent = next(
            s for s in direct_sensors if s._attr_unique_id == "PN123_direct_output_apparent_power"
        )
        self.assertEqual(apparent.native_unit_of_measurement, "W")
        self.assertEqual(apparent.device_class, "power")

        batt_type = next(s for s in qpiri_sensors if s._attr_unique_id == "PN123_direct_battery_type")
        self.assertEqual(batt_type.native_value, "USER")
        self.assertIn("USER", batt_type.options)

        sensor_state_class = sys.modules["homeassistant.components.sensor"].SensorStateClass
        for sensor in direct_sensors:
            self.assertEqual(
                sensor.state_class,
                sensor_state_class.MEASUREMENT,
                f"Expected MEASUREMENT on direct telemetry sensor {sensor._attr_unique_id}",
            )
        for sensor in qpiri_sensors:
            self.assertIsNone(
                sensor.state_class,
                f"Expected None state_class on static QPIRI sensor {sensor._attr_unique_id}",
            )

    def test_direct_energy_legacy_unique_ids_and_soc_lifecycle(self) -> None:
        direct_payload = {
            "PN123": {
                "qpigs": {
                    "pv_charging_power": "500",
                    "output_active_power": "300",
                    "battery_voltage": "53.0",
                    "battery_charging_current": "0",
                    "battery_discharge_current": "0",
                },
                "qpigs2": {"pv_current": "2", "pv_voltage": "100"},
                "qpiri": {"bulk_charging_voltage": "56.0"},
            }
        }
        _, device, _, direct_coord = self._make_device(direct_data=direct_payload)

        ha_event = sys.modules["homeassistant.helpers.event"]
        ha_event.async_track_state_change_event.reset_mock()
        ha_er = sys.modules["homeassistant.helpers.entity_registry"]
        fake_registry = MagicMock()
        fake_registry.async_get_entity_id.return_value = "number.custom_renamed_capacity"
        ha_er.async_get.return_value = fake_registry

        fake_hass = MagicMock()
        fake_hass.states.get.return_value = sys.modules["homeassistant.core"].State("5000")

        sensors = self.direct_energy_mod.create_direct_energy_sensors(
            device, direct_coord, fake_hass
        )
        expected_ids = [
            "PN123_direct_direct_pv_power_energy",
            "PN123_direct_direct_pv2_power_energy",
            "PN123_direct_direct_inverter_out_power_energy",
            "PN123_direct_battery_in_power_energy",
            "PN123_direct_battery_out_power_energy",
            "PN123_direct_battery_state_of_charge",
        ]
        self.assertEqual([s._attr_unique_id for s in sensors], expected_ids)

        # Single state write per coordinator update on direct energy sensors
        pv_e = sensors[0]
        pv_e._handle_coordinator_update()
        self.assertEqual(pv_e._write_ha_state_calls, 1)

        # Listener must NOT be registered in __init__
        soc_sensor = sensors[-1]
        self.assertEqual(ha_event.async_track_state_change_event.call_count, 0)

        # Registered on async_added_to_hass via async_on_remove, resolving entity registry ID
        soc_sensor.hass = fake_hass
        soc_sensor._last_extra_data = FakeExtraData({"native_value": 75.0})
        asyncio.run(soc_sensor.async_added_to_hass())

        self.assertEqual(ha_event.async_track_state_change_event.call_count, 1)
        self.assertEqual(len(soc_sensor._on_remove_callbacks), 1)
        self.assertEqual(soc_sensor._capacity_entity_id, "number.custom_renamed_capacity")
        self.assertEqual(soc_sensor.native_value, 75.0)
        self.assertAlmostEqual(soc_sensor._calculator.accumulated_energy_wh, 3750.0)
        self.assertTrue(soc_sensor.available)

        # Missing float_charging_voltage must NOT crash _handle_coordinator_update
        soc_sensor._handle_coordinator_update()
        self.assertAlmostEqual(soc_sensor.native_value, 75.0)

        # Direct battery in/out power helpers return 0.0 (not None) when current is 0
        self.assertEqual(
            self.direct_energy_mod._direct_battery_in_power(direct_payload["PN123"]),
            0.0,
        )
        self.assertEqual(
            self.direct_energy_mod._direct_battery_out_power(direct_payload["PN123"]),
            0.0,
        )

        # Entity registry fallback to slugified entity_id when not registered
        fake_registry.async_get_entity_id.return_value = None
        fallback_soc = self.direct_energy_mod.DirectBatteryStateOfChargeSensor(
            device, direct_coord, fake_hass
        )
        self.assertEqual(
            fallback_soc._resolve_capacity_entity_id(),
            "number.inverter_a_vsoc_battery_capacity",
        )

    def test_sensor_platform_setup_counts(self) -> None:
        hub, _, _, _ = self._make_device(
            data={
                "PN123": {
                    "device": {"status": 0, "energyTotal": 1.0},
                    "device_extra": {"output_priority": "SBU"},
                    "pars": {
                        "parameter": [{"par": "p1", "name": "P1", "val": "1", "unit": "W"}]
                    },
                    "last_data": {"pars": {}},
                }
            },
            direct_data={"PN123": {"qpigs": {}, "qpigs2": {}, "qpiri": {}}},
        )
        entry = MagicMock()
        entry.runtime_data = hub
        entry.options = {"raw_sensors": True, "direct_request_protocol": True}
        added: list = []

        asyncio.run(self.sensor_mod.async_setup_entry(MagicMock(), entry, added.extend))
        # 22 init + 6 energy + 1 dynamic + 20 direct + 28 qpiri + 5 direct_energy + 1 vSoC = 83
        self.assertEqual(len(added), 83)

    def test_number_platform_and_float_assignment(self) -> None:
        hub, device, coord, _ = self._make_device(
            data={
                "PN123": {
                    "ctrl_fields": [
                        {"id": "max_charge", "name": "Max Charge", "unit": "A"},
                        {"id": "select_field", "name": "Mode", "item": [{"key": "0", "val": "A"}]},
                    ]
                }
            }
        )
        entry = MagicMock()
        entry.runtime_data = hub
        added: list = []
        asyncio.run(self.number_mod.async_setup_entry(MagicMock(), entry, added.extend))

        self.assertEqual(
            [e._attr_unique_id for e in added],
            ["PN123_settings_max_charge", "PN123_battery_capacity_wh"],
        )

        dyn_num = added[0]
        self.assertTrue(dyn_num.should_poll)
        asyncio.run(dyn_num.async_set_native_value(42.5))
        self.assertIsInstance(dyn_num.native_value, float)
        self.assertEqual(dyn_num.native_value, 42.5)
        coord.async_set_ctrl_param.assert_awaited_once_with(
            device.device_data, "max_charge", "42.5"
        )

        # Failed API write (non-zero err) must NOT overwrite existing native_value
        coord.async_set_ctrl_param = AsyncMock(return_value={"err": 1})
        asyncio.run(dyn_num.async_set_native_value(99.0))
        self.assertEqual(dyn_num.native_value, 42.5)

        # Exception during API write must NOT overwrite existing native_value
        coord.async_set_ctrl_param = AsyncMock(side_effect=RuntimeError("network error"))
        asyncio.run(dyn_num.async_set_native_value(88.0))
        self.assertEqual(dyn_num.native_value, 42.5)

        # Successful API write returning None (e.g. {"err": 0} without "dat") MUST update state
        coord.async_set_ctrl_param = AsyncMock(return_value=None)
        asyncio.run(dyn_num.async_set_native_value(55.5))
        self.assertEqual(dyn_num.native_value, 55.5)

        # Integral values are sent without decimals ("90", not "90.0"): SoC
        # fields reject the decimal form as out of range.
        coord.async_set_ctrl_param = AsyncMock(return_value={"dat": "ok"})
        asyncio.run(dyn_num.async_set_native_value(90.0))
        coord.async_set_ctrl_param.assert_awaited_once_with(
            device.device_data, "max_charge", "90"
        )
        self.assertEqual(dyn_num.native_value, 90.0)
        self.assertEqual(self.number_mod.format_ctrl_number(52.4), "52.4")
        self.assertEqual(self.number_mod.format_ctrl_number(7), "7")

        # Non-numeric API value during async_update must set native_value to None (not str)
        dyn_num._last_updated = None
        coord.async_get_ctrl_value = AsyncMock(return_value={"val": "N/A"})
        asyncio.run(dyn_num.async_update())
        self.assertIsNone(dyn_num.native_value)

        # Numeric API value with unit during async_update sets float native_value
        dyn_num._last_updated = None
        coord.async_get_ctrl_value = AsyncMock(return_value={"val": "54.2V"})
        asyncio.run(dyn_num.async_update())
        self.assertIsInstance(dyn_num.native_value, float)
        self.assertEqual(dyn_num.native_value, 54.2)

        # BatteryCapacityNumber restore & category check
        cap_num = added[1]
        cap_num._last_state = sys.modules["homeassistant.core"].State("4800")
        asyncio.run(cap_num.async_added_to_hass())
        self.assertEqual(cap_num.native_value, 4800.0)
        self.assertEqual(cap_num._attr_device_info["serial_number"], "SN12345")

        # EntityCategory.CONFIG on dynamic number, primary entity on BatteryCapacityNumber
        entity_cat = sys.modules["homeassistant.const"].EntityCategory
        self.assertEqual(dyn_num._attr_entity_category, entity_cat.CONFIG)
        self.assertIsNone(getattr(cap_num, "_attr_entity_category", None))
        self.assertEqual(cap_num._attr_native_unit_of_measurement, "Wh")

    def test_dynamic_number_units_from_ctrl_fields_fixtures(self) -> None:
        fixtures_root = Path(__file__).resolve().parent / "devcodes"
        fields_2376 = json.loads(
            (fixtures_root / "2376" / "queryDeviceCtrlField.json").read_text(encoding="utf-8")
        )["dat"]["field"]
        fields_2341 = json.loads(
            (fixtures_root / "2341" / "queryDeviceCtrlField.json").read_text(encoding="utf-8")
        )["dat"]["field"]

        _, device, coord, _ = self._make_device(data={"PN123": {"ctrl_fields": fields_2376}})
        numbers_2376 = {
            f["id"]: self.number_mod.InverterDynamicSettingNumber(device, coord, f)
            for f in fields_2376
            if "item" not in f
        }
        self.assertEqual(numbers_2376["bat_eybond_ctrl_79"]._attr_native_unit_of_measurement, "min")
        self.assertEqual(numbers_2376["bat_eybond_ctrl_76"]._attr_native_unit_of_measurement, "A")
        self.assertEqual(numbers_2376["bat_eybond_ctrl_82"]._attr_native_unit_of_measurement, "%")
        self.assertEqual(numbers_2376["bat_eybond_ctrl_81"]._attr_native_unit_of_measurement, "day")
        self.assertEqual(numbers_2376["bat_eybond_ctrl_68"]._attr_native_unit_of_measurement, "V")

        # Field without unit (2341 sys_system_time) and whitespace-only unit normalize to None
        sys_time_field = next(f for f in fields_2341 if f["id"] == "sys_system_time")
        sys_time_num = self.number_mod.InverterDynamicSettingNumber(device, coord, sys_time_field)
        self.assertIsNone(sys_time_num._attr_native_unit_of_measurement)

        blank_unit_num = self.number_mod.InverterDynamicSettingNumber(
            device, coord, {"id": "blank_u", "name": "Blank Unit", "unit": "   "}
        )
        self.assertIsNone(blank_unit_num._attr_native_unit_of_measurement)

    def test_select_platform_and_output_priority(self) -> None:
        hub, device, coord, _ = self._make_device(
            data={
                "PN123": {
                    "device_extra": {"output_priority": "SBU"},
                    "ctrl_fields": [
                        {
                            "id": "mode_sel",
                            "name": "Work Mode",
                            "item": [{"key": "0", "val": "Eco"}, {"key": "1", "val": "Normal"}],
                        }
                    ],
                }
            }
        )
        entry = MagicMock()
        entry.runtime_data = hub
        entry.options = {"dynamic_settings": True}
        added: list = []
        asyncio.run(self.select_mod.async_setup_entry(MagicMock(), entry, added.extend))

        self.assertEqual(
            [e._attr_unique_id for e in added],
            ["PN123_output_priority", "PN123_settings_mode_sel"],
        )

        out_sel = added[0]
        self.assertEqual(out_sel.current_option, "SBU")
        self.assertIn("SBU", out_sel.options)
        asyncio.run(out_sel.async_select_option("Solar"))
        coord.async_set_output_priority.assert_awaited_once()
        self.assertEqual(out_sel.current_option, "Solar")

        dyn_sel = added[1]
        self.assertFalse(hasattr(self.select_mod.InverterDynamicSettingSelect, "native_value"))
        coord.async_get_ctrl_value = AsyncMock(return_value={"val": "eco"})
        asyncio.run(dyn_sel.async_update())
        self.assertEqual(dyn_sel.current_option, "Eco")

        # Second call within TTL must hit cache without another API call
        asyncio.run(dyn_sel.async_update())
        self.assertEqual(coord.async_get_ctrl_value.await_count, 1)

        # Successful write returning None ({"err": 0} without "dat") updates option
        coord.async_set_ctrl_param = AsyncMock(return_value=None)
        asyncio.run(dyn_sel.async_select_option("Normal"))
        self.assertEqual(dyn_sel.current_option, "Normal")

        # Write raising exception must NOT overwrite current_option
        coord.async_set_ctrl_param = AsyncMock(side_effect=RuntimeError("timeout"))
        asyncio.run(dyn_sel.async_select_option("Eco"))
        self.assertEqual(dyn_sel.current_option, "Normal")

        # EntityCategory.CONFIG on dynamic select; primary control on output priority select
        entity_cat = sys.modules["homeassistant.const"].EntityCategory
        self.assertEqual(dyn_sel._attr_entity_category, entity_cat.CONFIG)
        self.assertIsNone(getattr(out_sel, "_attr_entity_category", None))

        # Key-based value matching (e.g. API returns key "1" instead of label "Normal")
        dyn_sel._last_updated = None
        coord.async_get_ctrl_value = AsyncMock(return_value={"val": "1"})
        asyncio.run(dyn_sel.async_update())
        self.assertEqual(dyn_sel.current_option, "Normal")

        # Write-only / read-error parameter stays available with current_option=None
        dyn_sel2 = self.select_mod.InverterDynamicSettingSelect(
            device,
            coord,
            {"id": "bad_sel", "name": "Bad", "item": [{"key": "0", "val": "Eco"}]},
        )
        coord.async_get_ctrl_value = AsyncMock(return_value={"err": 12})
        asyncio.run(dyn_sel2.async_update())
        self.assertTrue(dyn_sel2.available)
        self.assertIsNone(dyn_sel2.current_option)

    def test_endpoint_dumps_dynamic_dedup_and_select_cleanup(self) -> None:
        dumps_root = Path(__file__).resolve().parent.parent / "endpoint_dumps"
        pars_es = json.loads(
            (dumps_root / "1766779975584__queryDeviceParsEs.json").read_text(encoding="utf-8")
        )["dat"]
        last_data = json.loads(
            (dumps_root / "1766779973251__querySPDeviceLastData.json").read_text(encoding="utf-8")
        )["dat"]
        ctrl_fields = json.loads(
            (dumps_root / "1766779979224__queryDeviceCtrlField.json").read_text(encoding="utf-8")
        )["dat"]["field"]

        hub, device, coord, _ = self._make_device(
            inverter_id="Q0048062245666",
            name="Anenji 6200W",
            data={
                "Q0048062245666": {
                    "pars": pars_es,
                    "last_data": last_data,
                    "ctrl_fields": ctrl_fields,
                    "device_extra": {"output_priority": "SUB"},
                }
            },
        )
        device.device_data["devcode"] = 2376

        # 1) Dynamic raw sensors: strictly deduplicated by normalized parameter name
        raw_sensors = self.dynamic_sensor_mod.create_dynamic_sensors(device, coord)
        norm_names = [s._attr_name.lower() for s in raw_sensors]
        self.assertEqual(len(norm_names), len(set(norm_names)))
        self.assertEqual(len(raw_sensors), 16)

        by_uid = {s._attr_unique_id: s for s in raw_sensors}
        # Output Active Power kept from SP_LAST_DATA (W), not duplicated from PARS_ES (kW)
        self.assertIn("Q0048062245666_raw_last_data_bc_load_active_power", by_uid)
        self.assertNotIn("Q0048062245666_raw_pars_bc_load_active_power", by_uid)
        self.assertEqual(
            by_uid["Q0048062245666_raw_last_data_bc_load_active_power"].native_unit_of_measurement,
            "W",
        )
        # Load Percent must NOT have BATTERY device_class; Battery percentage MUST have BATTERY
        sensor_dc = sys.modules["homeassistant.components.sensor"].SensorDeviceClass
        self.assertIsNone(by_uid["Q0048062245666_raw_last_data_bc_eybond_read_37"].device_class)
        self.assertEqual(
            by_uid["Q0048062245666_raw_pars_bt_battery_capacity"].device_class,
            sensor_dc.BATTERY,
        )

        # 2) Select setup: skips duplicate output priority dynamic select (bse_eybond_ctrl_49)
        entry = MagicMock()
        entry.runtime_data = hub
        entry.options = {"dynamic_settings": True}
        selects: list = []
        asyncio.run(self.select_mod.async_setup_entry(MagicMock(), entry, selects.extend))
        select_uids = [e._attr_unique_id for e in selects]
        self.assertIn("Q0048062245666_output_priority", select_uids)
        self.assertNotIn("Q0048062245666_settings_bse_eybond_ctrl_49", select_uids)

        # 3) Write-only/unreadable select fields remain available with current_option=None
        write_only_ids = {
            "Q0048062245666_settings_bat_eybond_ctrl_66",
            "Q0048062245666_settings_sys_eybond_ctrl_95",
            "Q0048062245666_settings_sys_exit_fault_mode",
            "Q0048062245666_settings_sys_forced_eq_charging",
            "Q0048062245666_settings_sys_eybond_ctrl_96",
        }
        coord.async_get_ctrl_value = AsyncMock(return_value={"err": 12, "desc": "ERR_FAIL"})
        for sel in selects:
            if sel._attr_unique_id in write_only_ids:
                asyncio.run(sel.async_update())
                self.assertTrue(sel.available, f"{sel._attr_unique_id} must stay available")
                self.assertIsNone(sel.current_option)


if __name__ == "__main__":
    unittest.main()
