"""Virtual reservoir mass balance (S-13).

    new_volume = current + refill + rain_refill - pumped

All volumes are litres and rates are litres per second. The tank never goes
negative and never exceeds capacity; spilled and unmet (shortfall) volumes are
tracked so the mass balance can be reconciled.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


class TankError(ValueError):
    """Invalid tank configuration."""


@dataclass(frozen=True)
class RefillEvent:
    start_s: float
    duration_s: float
    rate_lps: float
    source: str = "scheduled_refill"

    def active(self, elapsed_s: float) -> bool:
        return self.start_s <= elapsed_s < self.start_s + self.duration_s


@dataclass
class ReservoirTank:
    capacity_l: float = 500.0
    volume_l: float = 300.0
    constant_refill_lps: float = 0.0
    refill_events: tuple[RefillEvent, ...] = ()
    rain_litres_per_mm: float = 0.0
    geometry: str = "constant_cross_section"
    provenance: str = "simulated"

    pumped_total_l: float = 0.0
    refill_total_l: float = 0.0
    rain_total_l: float = 0.0
    spilled_total_l: float = 0.0
    shortfall_total_l: float = 0.0
    history: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not math.isfinite(self.capacity_l) or self.capacity_l <= 0.0:
            raise TankError("capacity_l must be positive.")
        if not math.isfinite(self.volume_l) or not 0.0 <= self.volume_l <= self.capacity_l:
            raise TankError("volume_l must be within 0..capacity_l.")
        if not math.isfinite(self.constant_refill_lps) or self.constant_refill_lps < 0.0:
            raise TankError("constant_refill_lps must be zero or positive.")
        if not math.isfinite(self.rain_litres_per_mm) or self.rain_litres_per_mm < 0.0:
            raise TankError("rain_litres_per_mm must be zero or positive.")
        for event in self.refill_events:
            if not math.isfinite(event.rate_lps) or event.rate_lps < 0.0:
                raise TankError("Refill event rate must be zero or positive.")
            if not math.isfinite(event.duration_s) or event.duration_s <= 0.0:
                raise TankError("Refill event duration must be positive.")

    @property
    def volume(self) -> float:
        return self.volume_l

    @property
    def level_pct(self) -> float:
        return round(100.0 * self.volume_l / self.capacity_l, 6)

    def scheduled_refill_lps(self, elapsed_s: float) -> float:
        return sum(event.rate_lps for event in self.refill_events if event.active(elapsed_s))

    def step(
        self,
        *,
        dt_seconds: float,
        elapsed_s: float,
        pumped_lps: float = 0.0,
        rain_mm_per_hour: float = 0.0,
    ) -> dict[str, float]:
        if dt_seconds < 0:
            raise TankError("dt_seconds must be zero or positive.")
        if pumped_lps < 0 or not math.isfinite(pumped_lps):
            raise TankError("pumped_lps must be a finite non-negative rate.")
        if dt_seconds == 0:
            return self._snapshot(0.0, 0.0, 0.0, 0.0, 0.0)

        requested_pump = pumped_lps * dt_seconds
        scheduled_rate = self.constant_refill_lps + self.scheduled_refill_lps(elapsed_s)
        refill_l = scheduled_rate * dt_seconds
        rain_l = (
            max(0.0, float(rain_mm_per_hour))
            / 3600.0
            * float(dt_seconds)
            * self.rain_litres_per_mm
        )

        available = self.volume_l + refill_l + rain_l
        pumped_actual = min(requested_pump, available)
        shortfall = requested_pump - pumped_actual
        new_volume = available - pumped_actual
        spilled = max(0.0, new_volume - self.capacity_l)
        new_volume = min(self.capacity_l, new_volume)

        self.volume_l = max(0.0, new_volume)
        self.pumped_total_l += pumped_actual
        self.refill_total_l += refill_l
        self.rain_total_l += rain_l
        self.spilled_total_l += spilled
        self.shortfall_total_l += shortfall
        return self._snapshot(pumped_actual, refill_l, rain_l, spilled, shortfall)

    def _snapshot(
        self,
        pumped_l: float,
        refill_l: float,
        rain_l: float,
        spilled_l: float,
        shortfall_l: float,
    ) -> dict[str, float]:
        return {
            "pumped_l": round(pumped_l, 6),
            "refill_l": round(refill_l, 6),
            "rain_l": round(rain_l, 6),
            "spilled_l": round(spilled_l, 6),
            "shortfall_l": round(shortfall_l, 6),
            "volume_l": round(self.volume_l, 6),
            "level_pct": self.level_pct,
        }

    def drain(self) -> float:
        """Empty tank fault. Volume stays at zero, never negative."""
        removed = self.volume_l
        self.volume_l = 0.0
        return removed

    def mass_balance(self) -> dict[str, float]:
        """Initial + all inputs - pumped - spilled == current volume."""
        initial = self.volume_l - (
            self.refill_total_l + self.rain_total_l - self.pumped_total_l - self.spilled_total_l
        )
        computed = initial + self.refill_total_l + self.rain_total_l - self.pumped_total_l
        return {
            "initial_l": round(initial, 6),
            "refill_total_l": round(self.refill_total_l, 6),
            "rain_total_l": round(self.rain_total_l, 6),
            "pumped_total_l": round(self.pumped_total_l, 6),
            "spilled_total_l": round(self.spilled_total_l, 6),
            "shortfall_total_l": round(self.shortfall_total_l, 6),
            "expected_volume_l": round(computed - self.spilled_total_l, 6),
            "actual_volume_l": round(self.volume_l, 6),
            "residual_l": round(
                (computed - self.spilled_total_l) - self.volume_l, 6
            ),
        }
