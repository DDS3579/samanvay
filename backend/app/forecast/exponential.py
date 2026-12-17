"""Model 1: per-farm exponential soil-drying baseline.

Mathematical model (moisture ``m`` in percentage points, ``t`` in hours):

    m(t) = m_min + (m0 - m_min) * exp(-k * t)

Fitting linearises the decay:

    ln(m - m_min) = ln(m0 - m_min) - k * t

where ``t`` is actual elapsed time in hours. The fit uses only calibrated,
valid observations from the preceding two hours, excludes watering and
rain-affected intervals, and rejects fits that are too short, not drying,
outside plausible bounds or numerically unstable.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from backend.app.forecast.features import Observation, observation_eligible, valid_moisture

DEFAULT_FIT_WINDOW_S = 2 * 3600.0
DEFAULT_MIN_SAMPLES = 4
DEFAULT_MIN_SPAN_S = 10 * 60.0
DEFAULT_MIN_MARGIN_PCT = 1.0
DEFAULT_MIN_K = 1e-4
DEFAULT_MAX_K = 2.0
DEFAULT_MIN_RESIDUAL_R2 = 0.3

FIT_VALID = "valid"
REASON_INSUFFICIENT = "INSUFFICIENT_DRYING_HISTORY"
REASON_TOO_CLOSE_TO_MIN = "OBSERVATIONS_TOO_CLOSE_TO_M_MIN"
REASON_NOT_DRYING = "NOT_DRYING"
REASON_OUT_OF_BOUNDS = "UNSTABLE_FIT_K_OUT_OF_BOUNDS"
REASON_UNSTABLE = "UNSTABLE_FIT"


@dataclass(frozen=True)
class ExponentialFit:
    farm_id: str
    valid: bool
    k_per_hour: float | None = None
    m_min: float | None = None
    m0: float | None = None
    sample_count: int = 0
    window_start: float | None = None
    window_end: float | None = None
    residual_r2: float | None = None
    reason: str | None = None
    status: str = FIT_VALID

    def as_dict(self) -> dict[str, Any]:
        return {
            "farm_id": self.farm_id,
            "valid": self.valid,
            "status": self.status,
            "k_per_hour": self.k_per_hour,
            "m_min": self.m_min,
            "m0": self.m0,
            "sample_count": self.sample_count,
            "fit_window_start": self.window_start,
            "fit_window_end": self.window_end,
            "residual_r2": self.residual_r2,
            "reason": self.reason,
        }


def _in_intervals(ts: float, intervals: Iterable[tuple[float, float]]) -> bool:
    for start, end in intervals:
        low, high = (start, end) if start <= end else (end, start)
        if low <= ts <= high:
            return True
    return False


def fit_exponential_decay(
    farm_id: str,
    observations: Sequence[Observation],
    *,
    end_ts: float,
    m_min: float,
    window_s: float = DEFAULT_FIT_WINDOW_S,
    exclude_intervals: Sequence[tuple[float, float]] = (),
    min_samples: int = DEFAULT_MIN_SAMPLES,
    min_span_s: float = DEFAULT_MIN_SPAN_S,
    min_margin_pct: float = DEFAULT_MIN_MARGIN_PCT,
    min_k: float = DEFAULT_MIN_K,
    max_k: float = DEFAULT_MAX_K,
    min_residual_r2: float = DEFAULT_MIN_RESIDUAL_R2,
) -> ExponentialFit:
    """Fit one farm's drying coefficient ``k``. Never invents a coefficient."""
    if not math.isfinite(end_ts) or not math.isfinite(m_min) or not 0.0 <= m_min < 100.0:
        return ExponentialFit(
            farm_id=farm_id,
            valid=False,
            m_min=m_min if math.isfinite(m_min) else None,
            reason=REASON_UNSTABLE,
            status="invalid_configuration",
        )
    start_ts = end_ts - window_s
    points: dict[float, float] = {}
    close_to_minimum = 0
    for observation in observations:
        if observation.ts < start_ts or observation.ts > end_ts:
            continue
        if _in_intervals(observation.ts, exclude_intervals):
            continue
        if not observation_eligible(observation):
            continue
        value = valid_moisture(observation.soil_moisture_pct)
        if value is None:
            continue
        margin = value - m_min
        if margin < min_margin_pct:
            close_to_minimum += 1
            continue
        points[observation.ts] = value

    ordered = sorted(points.items())
    if len(ordered) < min_samples:
        reason = (
            REASON_TOO_CLOSE_TO_MIN
            if close_to_minimum > 0 and len(ordered) + close_to_minimum >= min_samples
            else REASON_INSUFFICIENT
        )
        return ExponentialFit(
            farm_id=farm_id,
            valid=False,
            m_min=m_min,
            sample_count=len(ordered),
            window_start=start_ts,
            window_end=end_ts,
            reason=reason,
            status="insufficient_data",
        )
    span = ordered[-1][0] - ordered[0][0]
    if span < min_span_s:
        return ExponentialFit(
            farm_id=farm_id,
            valid=False,
            m_min=m_min,
            sample_count=len(ordered),
            window_start=ordered[0][0],
            window_end=ordered[-1][0],
            reason=REASON_INSUFFICIENT,
            status="insufficient_data",
        )

    origin = ordered[0][0]
    xs = [(ts - origin) / 3600.0 for ts, _ in ordered]
    ys = [math.log(value - m_min) for _, value in ordered]
    count = float(len(xs))
    mean_x = sum(xs) / count
    mean_y = sum(ys) / count
    variance = sum((x - mean_x) ** 2 for x in xs)
    if variance <= 1e-12:
        return ExponentialFit(
            farm_id=farm_id,
            valid=False,
            m_min=m_min,
            sample_count=len(ordered),
            window_start=ordered[0][0],
            window_end=ordered[-1][0],
            reason=REASON_UNSTABLE,
            status="unstable",
        )
    covariance = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=False))
    slope = covariance / variance
    if slope >= 0.0:
        return ExponentialFit(
            farm_id=farm_id,
            valid=False,
            m_min=m_min,
            sample_count=len(ordered),
            window_start=ordered[0][0],
            window_end=ordered[-1][0],
            reason=REASON_NOT_DRYING,
            status="not_drying",
        )
    k = -slope
    if not math.isfinite(k) or not min_k <= k <= max_k:
        return ExponentialFit(
            farm_id=farm_id,
            valid=False,
            m_min=m_min,
            sample_count=len(ordered),
            window_start=ordered[0][0],
            window_end=ordered[-1][0],
            reason=REASON_OUT_OF_BOUNDS,
            status="unstable",
        )
    intercept = mean_y - slope * mean_x
    ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys, strict=False))
    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    residual_r2 = 1.0 - ss_res / ss_tot if ss_tot > 1e-12 else 1.0
    if not math.isfinite(residual_r2) or residual_r2 < min_residual_r2:
        return ExponentialFit(
            farm_id=farm_id,
            valid=False,
            m_min=m_min,
            sample_count=len(ordered),
            window_start=ordered[0][0],
            window_end=ordered[-1][0],
            residual_r2=residual_r2,
            reason=REASON_UNSTABLE,
            status="unstable",
        )
    m0_est = m_min + math.exp(intercept)
    return ExponentialFit(
        farm_id=farm_id,
        valid=True,
        k_per_hour=k,
        m_min=m_min,
        m0=m0_est,
        sample_count=len(ordered),
        window_start=ordered[0][0],
        window_end=ordered[-1][0],
        residual_r2=residual_r2,
        reason=None,
        status=FIT_VALID,
    )


def predict_exponential(
    current_moisture: float,
    *,
    m_min: float,
    k_per_hour: float,
    hours: float,
) -> float | None:
    """Raw exponential prediction. Returns ``None`` for unsupported inputs."""
    if not all(
        math.isfinite(item) for item in (current_moisture, m_min, k_per_hour, hours)
    ):
        return None
    if k_per_hour <= 0.0 or hours < 0.0:
        return None
    if not 0.0 <= m_min < 100.0:
        return None
    margin = current_moisture - m_min
    if margin <= 0.0:
        # The model cannot dry below its own minimum baseline.
        return None
    return m_min + margin * math.exp(-k_per_hour * hours)


def bound_moisture(
    raw_value: float | None, low: float = 0.0, high: float = 100.0
) -> tuple[float | None, bool]:
    """Clamp a prediction to physically meaningful [0, 100] percent bounds."""
    if raw_value is None or not math.isfinite(raw_value):
        return None, False
    bounded = min(high, max(low, raw_value))
    return bounded, bounded != raw_value
