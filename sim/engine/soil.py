"""Farm soil-moisture drying model (S-13).

Equation, with moisture m in percentage points and time in hours:

    dm/dt = -k * (1 + 0.04 * (air_temp - 25)) * (m - m_min)
            + irrigation_gain * pump_on
            + rain_gain

Units:
- k: inverse hours (illustrative range 0.04..0.12 per hour).
- dm/dt: percentage points per hour.
- air_temp: Celsius.
- m_min: lower-equilibrium moisture, percentage points (default 15).
  This is a simulation parameter, not the S-10 wilt threshold.
- irrigation_gain: flow_lps * pct_per_litre * 3600, percentage points/hour.
- rain_gain: rain_mm_per_h * rain_gain_pct_per_hour_per_mm, percentage points/hour.

Parameters are illustrative simulation assumptions, not measured constants.
The integration is explicit Euler with dt_hours = dt_seconds / 3600, then
clamped to 0..100%. One-second steps are numerically stable for the configured
range; tests cover high acceleration equivalence.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

MOISTURE_MIN_PCT = 0.0
MOISTURE_MAX_PCT = 100.0
TEMPERATURE_SLOPE = 0.04
TEMPERATURE_REFERENCE_C = 25.0
MIN_TEMPERATURE_FACTOR = 0.1


class SoilModelError(ValueError):
    """Invalid soil-model configuration."""


@dataclass(frozen=True)
class SoilModel:
    k_per_hour: float = 0.08
    m_min: float = 15.0
    flow_lps: float = 0.06
    pct_per_litre: float = 2.0
    rain_gain_pct_per_hour_per_mm: float = 1.5
    min_temp_factor: float = MIN_TEMPERATURE_FACTOR
    provenance: str = "simulated"

    def __post_init__(self) -> None:
        if not math.isfinite(self.k_per_hour) or self.k_per_hour <= 0.0:
            raise SoilModelError("k_per_hour must be a positive number.")
        if not math.isfinite(self.m_min) or not 0.0 <= self.m_min < MOISTURE_MAX_PCT:
            raise SoilModelError("m_min must be within 0..100 (exclusive of 100).")
        if not math.isfinite(self.flow_lps) or self.flow_lps < 0.0:
            raise SoilModelError("flow_lps must be zero or positive.")
        if not math.isfinite(self.pct_per_litre) or self.pct_per_litre < 0.0:
            raise SoilModelError("pct_per_litre must be zero or positive.")
        if (
            not math.isfinite(self.rain_gain_pct_per_hour_per_mm)
            or self.rain_gain_pct_per_hour_per_mm < 0.0
        ):
            raise SoilModelError("rain gain must be zero or positive.")
        if not math.isfinite(self.min_temp_factor) or self.min_temp_factor <= 0.0:
            raise SoilModelError("min_temp_factor must be positive.")

    @property
    def irrigation_gain_pct_per_hour(self) -> float:
        return self.flow_lps * self.pct_per_litre * 3600.0

    def temperature_factor(self, air_temp_c: float) -> float:
        if not math.isfinite(air_temp_c):
            raise SoilModelError("air_temp_c must be finite.")
        raw = 1.0 + TEMPERATURE_SLOPE * (air_temp_c - TEMPERATURE_REFERENCE_C)
        # Extremely low configured temperatures could make the factor negative.
        # The documented bound keeps drying monotonic instead of reversing it.
        return max(self.min_temp_factor, raw)

    def drying_rate(self, moisture: float, air_temp_c: float) -> float:
        """Percentage points per hour from drying alone (non-positive)."""
        return (
            -self.k_per_hour
            * self.temperature_factor(air_temp_c)
            * (moisture - self.m_min)
        )

    def derivative(
        self,
        moisture: float,
        air_temp_c: float,
        *,
        pump_on: bool = False,
        rain_mm_per_hour: float = 0.0,
    ) -> float:
        rain = max(0.0, float(rain_mm_per_hour))
        rate = self.drying_rate(moisture, air_temp_c)
        if pump_on:
            rate += self.irrigation_gain_pct_per_hour
        rate += rain * self.rain_gain_pct_per_hour_per_mm
        return rate

    def step(
        self,
        moisture: float,
        *,
        dt_seconds: float,
        air_temp_c: float,
        pump_on: bool = False,
        rain_mm_per_hour: float = 0.0,
        pump_active_seconds: float | None = None,
    ) -> float:
        """Integrate one step and clamp to 0..100%.

        `pump_active_seconds` allows a partial step when a pump turns off
        mid-step. It never exceeds `dt_seconds`.
        """
        if dt_seconds < 0:
            raise SoilModelError("dt_seconds must be zero or positive.")
        if dt_seconds == 0:
            return clamp_moisture(moisture)
        active_s = float(dt_seconds if pump_active_seconds is None else pump_active_seconds)
        active_s = min(max(active_s, 0.0), float(dt_seconds))
        drying_and_rain_rate = self.drying_rate(moisture, air_temp_c) + (
            max(0.0, float(rain_mm_per_hour)) * self.rain_gain_pct_per_hour_per_mm
        )
        dm = drying_and_rain_rate * (float(dt_seconds) / 3600.0)
        if pump_on:
            dm += self.irrigation_gain_pct_per_hour * (active_s / 3600.0)
        value = float(moisture) + dm
        if not math.isfinite(value):
            raise SoilModelError("Soil moisture became non-finite.")
        return clamp_moisture(value)


def clamp_moisture(value: float) -> float:
    return max(MOISTURE_MIN_PCT, min(MOISTURE_MAX_PCT, float(value)))
