"""Training sample construction for direct (30/60 minute) models.

A training sample at time ``t`` contains features computed only from rows at
or before ``t`` and targets from calibrated observations at ``t + 30min`` and
``t + 60min``. Examples whose target horizon crosses an invalid record or an
unsupported data gap are excluded.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from backend.app.forecast.features import (
    DEFAULT_EMA_ALPHA,
    DEFAULT_EMA_GAP_RESET_S,
    DEFAULT_ENV_MAX_AGE_S,
    Observation,
    extract_feature_rows,
    observation_eligible,
    valid_moisture,
)

HORIZON_30M_S = 1800
HORIZON_60M_S = 3600
DEFAULT_HORIZONS: tuple[int, ...] = (HORIZON_30M_S, HORIZON_60M_S)
DEFAULT_TARGET_TOLERANCE_FLOOR_S = 60.0
DEFAULT_MIN_GAP_S = 120.0
DEFAULT_MAX_GAP_FACTOR = 2.5
DEFAULT_TRAINING_WINDOW_S = 3 * 24 * 3600.0


@dataclass(frozen=True)
class TrainingExample:
    farm_id: str
    ts: float
    features: dict[str, float | None]
    targets: dict[int, float | None]
    current_moisture: float
    missing: tuple[str, ...] = ()

    def target(self, horizon_s: int) -> float | None:
        return self.targets.get(horizon_s)


def _median_interval(sorted_ts: Sequence[float]) -> float | None:
    deltas = [
        right - left for left, right in zip(sorted_ts, sorted_ts[1:], strict=False) if right > left
    ]
    if not deltas:
        return None
    deltas.sort()
    middle = len(deltas) // 2
    if len(deltas) % 2:
        return float(deltas[middle])
    return (deltas[middle - 1] + deltas[middle]) / 2.0


def filter_observations_window(
    observations: Sequence[Observation], *, now: float, window_s: float
) -> list[Observation]:
    """Keep observations inside ``[now - window_s, now]`` (no future rows)."""
    start = now - window_s
    return sorted(
        (item for item in observations if start <= item.ts <= now),
        key=lambda item: item.ts,
    )


def build_training_examples(
    observations: Sequence[Observation],
    *,
    feature_names: Sequence[str] | None = None,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    watering_completed_timestamps: Sequence[float] = (),
    exclude_intervals: Sequence[tuple[float, float]] = (),
    include_rain: bool = False,
    farm_id: str = "",
    tolerance_floor_s: float = DEFAULT_TARGET_TOLERANCE_FLOOR_S,
    min_gap_s: float = DEFAULT_MIN_GAP_S,
    max_gap_factor: float = DEFAULT_MAX_GAP_FACTOR,
    alpha: float = DEFAULT_EMA_ALPHA,
    gap_reset_s: float = DEFAULT_EMA_GAP_RESET_S,
    env_max_age_s: float = DEFAULT_ENV_MAX_AGE_S,
) -> list[TrainingExample]:
    """Build direct-horizon training examples from timestamped observations."""
    del feature_names  # Schema is resolved by extract_feature_rows.
    ordered = sorted(observations, key=lambda item: item.ts)
    feature_rows = extract_feature_rows(
        ordered,
        watering_completed_timestamps=watering_completed_timestamps,
        include_rain=include_rain,
        farm_id=farm_id,
        alpha=alpha,
        gap_reset_s=gap_reset_s,
        env_max_age_s=env_max_age_s,
    )
    if not feature_rows:
        return []

    eligible_by_ts: dict[float, float] = {}
    invalid_ts: list[float] = []
    for observation in ordered:
        if observation_eligible(observation):
            value = valid_moisture(observation.soil_moisture_pct)
            if value is not None:
                eligible_by_ts[observation.ts] = value
        else:
            invalid_ts.append(observation.ts)
    valid_ts = sorted(eligible_by_ts)
    if len(valid_ts) < 2:
        return []
    median = _median_interval(valid_ts)
    tolerance = max(float(tolerance_floor_s), 0.5 * median) if median else tolerance_floor_s
    gap_limit = (
        max(float(min_gap_s), float(max_gap_factor) * median) if median else float(min_gap_s)
    )

    examples: list[TrainingExample] = []
    for row in feature_rows:
        if _intersects(row.ts, row.ts, exclude_intervals):
            continue
        targets: dict[int, float | None] = {}
        for horizon in horizons:
            target_ts = row.ts + float(int(horizon))
            if _intersects(row.ts, target_ts, exclude_intervals):
                targets[int(horizon)] = None
                continue
            target = _resolve_target(
                row.ts,
                int(horizon),
                valid_ts=valid_ts,
                eligible_by_ts=eligible_by_ts,
                invalid_ts=invalid_ts,
                tolerance_s=tolerance,
                gap_limit_s=gap_limit,
            )
            targets[int(horizon)] = target
        if any(value is not None for value in targets.values()):
            examples.append(
                TrainingExample(
                    farm_id=farm_id,
                    ts=row.ts,
                    features=dict(row.features),
                    targets=targets,
                    current_moisture=row.current_moisture,
                    missing=row.missing,
                )
            )
    return examples


def _intersects(start: float, end: float, intervals: Sequence[tuple[float, float]]) -> bool:
    for left, right in intervals:
        low, high = (left, right) if left <= right else (right, left)
        if low <= end and start <= high:
            return True
    return False


def _resolve_target(
    base_ts: float,
    horizon_s: int,
    *,
    valid_ts: Sequence[float],
    eligible_by_ts: dict[float, float],
    invalid_ts: Sequence[float],
    tolerance_s: float,
    gap_limit_s: float,
) -> float | None:
    desired = base_ts + float(horizon_s)
    if desired <= base_ts:
        return None
    index = bisect.bisect_left(valid_ts, desired)
    candidates = []
    if index < len(valid_ts):
        candidates.append(valid_ts[index])
    if index > 0:
        candidates.append(valid_ts[index - 1])
    if not candidates:
        return None
    target_ts = min(candidates, key=lambda item: abs(item - desired))
    if target_ts <= base_ts or abs(target_ts - desired) > tolerance_s:
        return None

    # An invalid/excluded record inside the target horizon is an unsupported gap.
    left = bisect.bisect_right(invalid_ts, base_ts)
    right = bisect.bisect_right(invalid_ts, target_ts)
    if right > left:
        return None

    # Check that no valid-observation gap inside the horizon exceeds the limit.
    start_index = bisect.bisect_left(valid_ts, base_ts)
    end_index = bisect.bisect_right(valid_ts, target_ts)
    window = valid_ts[start_index:end_index]
    if len(window) < 2:
        return None
    previous = window[0]
    for stamp in window[1:]:
        if stamp - previous > gap_limit_s:
            return None
        previous = stamp
    return eligible_by_ts.get(target_ts)


def target_statistics(examples: Sequence[TrainingExample], horizon_s: int) -> dict[str, Any]:
    with_target = [e for e in examples if e.target(horizon_s) is not None]
    return {
        "total_examples": len(examples),
        "with_target": len(with_target),
        "without_target": len(examples) - len(with_target),
    }


def finite_or_none(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except TypeError, ValueError:
        return None
    return number if math.isfinite(number) else None
