"""Pure-Python energy integration and virtual battery SoC calculators."""

from __future__ import annotations

from collections.abc import Callable
import time
from typing import Any


class TrapezoidalEnergyIntegrator:
    """Accumulates energy in Watt-hours (Wh) from power (W) samples via trapezoidal integration."""

    def __init__(
        self,
        initial_energy_wh: float = 0.0,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._total_wh: float = float(initial_energy_wh)
        self._time_fn: Callable[[], float] = time_fn
        self._prev_power_w: float | None = None
        self._prev_ts: float | None = None

    @property
    def total_energy_wh(self) -> float:
        """Return total accumulated energy in Wh."""
        return self._total_wh

    def restore(self, energy_wh: Any) -> float:
        """Restore persisted energy total and reset the integration window."""
        if energy_wh is None:
            self._total_wh = 0.0
        else:
            try:
                self._total_wh = float(energy_wh)
            except (TypeError, ValueError):
                self._total_wh = 0.0
        self.reset_sample_window()
        return self._total_wh

    def reset_sample_window(self) -> None:
        """Clear previous sample state so gaps do not integrate stale power."""
        self._prev_power_w = None
        self._prev_ts = None

    def add_sample(
        self,
        power_w: float | None,
        *,
        allow_negative: bool = False,
    ) -> float:
        """Add a power sample in Watts and return updated accumulated Wh."""
        if power_w is None:
            self.reset_sample_window()
            return self._total_wh

        try:
            numeric_power = float(power_w)
        except (TypeError, ValueError):
            self.reset_sample_window()
            return self._total_wh

        if not allow_negative and numeric_power < 0.0:
            numeric_power = 0.0

        now = self._time_fn()
        if self._prev_power_w is not None and self._prev_ts is not None:
            elapsed_seconds = now - self._prev_ts
            if elapsed_seconds > 0.0:
                self._total_wh += (
                    (elapsed_seconds / 3600.0)
                    * (self._prev_power_w + numeric_power)
                    / 2.0
                )

        self._prev_power_w = numeric_power
        self._prev_ts = now
        return self._total_wh


class VirtualSocCalculator:
    """Computes virtual battery State of Charge (%) via energy integration and voltage thresholds."""

    def __init__(
        self,
        time_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._time_fn: Callable[[], float] = time_fn
        self._battery_capacity_wh: float | None = None
        self._accumulated_energy_wh: float = 0.0
        self._restored_soc_percent: float | None = None
        self._accumulated_synced: bool = False
        self._prev_power_w: float | None = None
        self._prev_ts: float | None = None

    @property
    def capacity_wh(self) -> float | None:
        """Return configured battery capacity in Wh, or None if invalid/unset."""
        return self._battery_capacity_wh

    @property
    def has_valid_capacity(self) -> bool:
        """Return True when a positive battery capacity is configured."""
        return self._battery_capacity_wh is not None and self._battery_capacity_wh > 0.0

    @property
    def accumulated_energy_wh(self) -> float:
        """Return currently tracked stored battery energy in Wh."""
        return self._accumulated_energy_wh

    def set_capacity(self, capacity_wh: Any) -> float | None:
        """Set battery capacity in Wh and sync restored SoC if pending."""
        if capacity_wh is None:
            self._battery_capacity_wh = None
            return None

        try:
            parsed = float(capacity_wh)
        except (TypeError, ValueError):
            self._battery_capacity_wh = None
            return None

        if parsed <= 0.0:
            self._battery_capacity_wh = None
            return None

        self._battery_capacity_wh = parsed
        if self._restored_soc_percent is not None and not self._accumulated_synced:
            self._accumulated_energy_wh = (
                self._restored_soc_percent / 100.0
            ) * self._battery_capacity_wh
            self._accumulated_synced = True
        return self._battery_capacity_wh

    def restore_soc(self, soc_percent: Any) -> float | None:
        """Restore persisted SoC percentage and initialize accumulated Wh when capacity is known."""
        if soc_percent is None:
            self._restored_soc_percent = None
            return None

        try:
            parsed = float(soc_percent)
        except (TypeError, ValueError):
            self._restored_soc_percent = None
            return None

        clamped = max(0.0, min(100.0, parsed))
        self._restored_soc_percent = clamped
        if self.has_valid_capacity and self._battery_capacity_wh is not None:
            self._accumulated_energy_wh = (clamped / 100.0) * self._battery_capacity_wh
            self._accumulated_synced = True
        return clamped

    @staticmethod
    def compute_battery_power(
        charging_current: float,
        discharging_current: float,
        voltage: float,
    ) -> float:
        """Compute signed battery power in Watts (+ charging, - discharging, 0 idle)."""
        if charging_current > 0.0:
            return charging_current * voltage
        if discharging_current > 0.0:
            return -discharging_current * voltage
        return 0.0

    def update(
        self,
        current_power_w: float,
        current_voltage: float,
        bulk_voltage: float | None,
        floating_voltage: float | None,
    ) -> float | None:
        """Integrate power sample and return updated SoC percentage, or None if unavailable."""
        if not self.has_valid_capacity or self._battery_capacity_wh is None:
            return None
        if bulk_voltage is None or bulk_voltage <= 0.0:
            return None

        now = self._time_fn()
        if self._prev_power_w is not None and self._prev_ts is not None:
            elapsed_seconds = now - self._prev_ts
            if elapsed_seconds > 0.0:
                energy_increment = (
                    (elapsed_seconds / 3600.0)
                    * (self._prev_power_w + current_power_w)
                    / 2.0
                )
                self._accumulated_energy_wh += energy_increment

        self._prev_power_w = current_power_w
        self._prev_ts = now
        self._accumulated_synced = True

        max_capacity = self._battery_capacity_wh
        is_float_full = (
            floating_voltage is not None
            and current_voltage >= floating_voltage
            and 0.0 < current_power_w <= 2.0 * bulk_voltage
        )

        if current_voltage >= bulk_voltage or is_float_full:
            self._accumulated_energy_wh = max_capacity
            soc_percent = 100.0
        else:
            self._accumulated_energy_wh = max(
                0.0,
                min(max_capacity, self._accumulated_energy_wh),
            )
            soc_percent = (self._accumulated_energy_wh / max_capacity) * 100.0

        return max(0.0, min(100.0, soc_percent))
