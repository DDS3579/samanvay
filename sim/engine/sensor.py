"""Simulated sensor response, noise, drift and fault effects (S-13).

Truth and measurement are separate:
- truth: simulated physical moisture / tank volume
- measurement: noisy, drifting, possibly frozen/spiked raw sensor value

Raw telemetry stays contract v1.0 (no simulation field). The backend still
runs the normal S-08 calibration pipeline.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from sim.engine import random as sim_random


class SensorConfigError(ValueError):
    """Invalid sensor configuration."""


@dataclass(frozen=True)
class SoilSensorConfig:
    """Two-point linear sensor response assumed for the virtual probe.

    raw = dry_reference_raw + (wet_reference_raw - dry_reference_raw) * moisture / 100
    These references are illustrative simulation values, not S-08 records.
    """

    dry_reference_raw: int = 3200
    wet_reference_raw: int = 1200
    noise_sigma_pct: float = 0.8
    drift_pct_per_hour: float = 0.0
    drift_random_walk_pct_per_sqrt_hour: float = 0.0

    def __post_init__(self) -> None:
        if not 0 <= self.dry_reference_raw <= 4095 or not 0 <= self.wet_reference_raw <= 4095:
            raise SensorConfigError("Soil sensor references must be within ADC 0..4095.")
        if self.dry_reference_raw == self.wet_reference_raw:
            raise SensorConfigError("Soil sensor references must differ.")
        if self.noise_sigma_pct < 0.0:
            raise SensorConfigError("noise_sigma_pct must be zero or positive.")
        if self.drift_pct_per_hour < 0.0 or self.drift_random_walk_pct_per_sqrt_hour < 0.0:
            raise SensorConfigError("Drift values must be zero or positive.")

    def moisture_to_raw(self, moisture_pct: float) -> int:
        value = self.dry_reference_raw + (
            self.wet_reference_raw - self.dry_reference_raw
        ) * (float(moisture_pct) / 100.0)
        return int(round(max(0.0, min(4095.0, value))))

    def raw_to_moisture(self, raw: int) -> float:
        span = float(self.wet_reference_raw) - float(self.dry_reference_raw)
        return (float(raw) - float(self.dry_reference_raw)) / span * 100.0


@dataclass(frozen=True)
class ReservoirSensorConfig:
    """Constant-cross-section tank level geometry (explicit assumption)."""

    empty_distance_cm: float = 200.0
    full_distance_cm: float = 20.0
    noise_sigma_cm: float = 0.5
    geometry: str = "constant_cross_section"

    def __post_init__(self) -> None:
        if not 20.0 <= self.full_distance_cm < self.empty_distance_cm <= 400.0:
            raise SensorConfigError(
                "Reservoir distances must satisfy 20 <= full < empty <= 400 cm."
            )
        if self.noise_sigma_cm < 0.0:
            raise SensorConfigError("noise_sigma_cm must be zero or positive.")

    def volume_to_distance_cm(self, volume_l: float, capacity_l: float) -> float:
        if capacity_l <= 0.0:
            raise SensorConfigError("capacity_l must be positive.")
        fraction = max(0.0, min(1.0, float(volume_l) / float(capacity_l)))
        return self.empty_distance_cm - fraction * (
            self.empty_distance_cm - self.full_distance_cm
        )


@dataclass
class SoilSensor:
    node_id: str
    config: SoilSensorConfig
    seed: int
    drift_bias_pct: float = 0.0
    last_emitted_raw: float | None = None
    _step_index: int = 0
    _walk: float = 0.0
    _last_walk_hour: int = 0

    def _drift_at(self, elapsed_s: float) -> float:
        hours = max(0.0, float(elapsed_s)) / 3600.0
        linear = self.config.drift_pct_per_hour * hours
        if self.config.drift_random_walk_pct_per_sqrt_hour > 0.0:
            hour_index = int(hours)
            if hour_index > self._last_walk_hour:
                rng = sim_random.stream(
                    self.seed, "sensor-drift", self.node_id, "soil_raw", hour_index
                )
                steps = hour_index - self._last_walk_hour
                for _ in range(steps):
                    self._walk += rng.gauss(0.0, self.config.drift_random_walk_pct_per_sqrt_hour)
                self._last_walk_hour = hour_index
        return linear + self._walk + self.drift_bias_pct

    def read(
        self,
        moisture_truth_pct: float,
        *,
        elapsed_s: float,
        sample_index: int = 0,
        noise_enabled: bool = True,
    ) -> int:
        rng = sim_random.stream(
            self.seed, "sensor-noise", self.node_id, "soil_raw", sample_index
        )
        noise = rng.gauss(0.0, self.config.noise_sigma_pct) if noise_enabled else 0.0
        measured_pct = moisture_truth_pct + noise + self._drift_at(elapsed_s)
        raw = self.config.moisture_to_raw(measured_pct)
        if not math.isfinite(raw):  # defensive: never emit non-finite data
            raw = self.config.moisture_to_raw(moisture_truth_pct)
        self.last_emitted_raw = float(raw)
        return int(max(0, min(4095, raw)))


@dataclass
class ReservoirSensor:
    config: ReservoirSensorConfig = field(default_factory=ReservoirSensorConfig)
    seed: int = 1337
    drift_bias_cm: float = 0.0

    def read_distance(
        self,
        volume_l: float,
        capacity_l: float,
        *,
        elapsed_s: float,
        sample_index: int = 0,
        noise_enabled: bool = True,
    ) -> float:
        base = self.config.volume_to_distance_cm(volume_l, capacity_l)
        rng = sim_random.stream(
            self.seed, "sensor-noise", "reservoir", "dist_cm", sample_index
        )
        noise = rng.gauss(0.0, self.config.noise_sigma_cm) if noise_enabled else 0.0
        hours = max(0.0, float(elapsed_s)) / 3600.0
        value = base + noise + self.drift_bias_cm * hours
        return round(max(20.0, min(400.0, value)), 2)
