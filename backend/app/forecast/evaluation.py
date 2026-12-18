"""Time-ordered evaluation metrics and chronological splitting.

Time-series observations are never shuffled. R-squared is reported as
``None`` when it is undefined (fewer than two samples or a constant target).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


def mean_absolute_error(y_true: Sequence[float], y_pred: Sequence[float | None]) -> float | None:
    pairs = [
        (float(actual), float(predicted))
        for actual, predicted in zip(y_true, y_pred, strict=False)
        if predicted is not None and math.isfinite(float(predicted))
    ]
    if not pairs:
        return None
    return sum(abs(actual - predicted) for actual, predicted in pairs) / len(pairs)


def r_squared(y_true: Sequence[float], y_pred: Sequence[float | None]) -> float | None:
    """Coefficient of determination. Undefined cases return ``None``."""
    pairs = [
        (float(actual), float(predicted))
        for actual, predicted in zip(y_true, y_pred, strict=False)
        if predicted is not None and math.isfinite(float(predicted))
    ]
    if len(pairs) < 2:
        return None
    mean_true = sum(actual for actual, _ in pairs) / len(pairs)
    ss_tot = sum((actual - mean_true) ** 2 for actual, _ in pairs)
    if ss_tot <= 1e-12:
        # A constant target has no variance, so R-squared is undefined.
        return None
    ss_res = sum((actual - predicted) ** 2 for actual, predicted in pairs)
    return 1.0 - ss_res / ss_tot


@dataclass(frozen=True)
class EvaluationMetrics:
    farm_id: str
    horizon_s: int
    model_name: str
    model_version: str | None
    provenance: str
    sample_count: int
    mae: float | None
    r2: float | None
    interval_start: float | None
    interval_end: float | None
    persistence_mae: float | None = None
    persistence_r2: float | None = None
    persistence_sample_count: int = 0
    beats_persistence: bool | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "farm_id": self.farm_id,
            "horizon_s": self.horizon_s,
            "horizon_minutes": self.horizon_s / 60.0,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "provenance": self.provenance,
            "sample_count": self.sample_count,
            "mae": self.mae,
            "r2": self.r2,
            "interval_start": self.interval_start,
            "interval_end": self.interval_end,
            "persistence_baseline": {
                "sample_count": self.persistence_sample_count,
                "mae": self.persistence_mae,
                "r2": self.persistence_r2,
            },
            "beats_persistence": self.beats_persistence,
        }


def chronological_indices(count: int, fraction: float = 0.8) -> tuple[range, range]:
    """Split ordered indices into an earlier train part and later validation part."""
    if count < 2:
        return range(0), range(0)
    if not 0.0 < fraction < 1.0:
        raise ValueError("fraction must be between 0 and 1.")
    split = int(count * fraction)
    split = min(max(split, 1), count - 1)
    return range(0, split), range(split, count)


def chronological_split_examples(
    examples: Sequence[Any],
    *,
    max_horizon_s: int,
    fraction: float = 0.8,
) -> tuple[list[Any], list[Any], float | None]:
    """Chronological train/validation split with a purge gap.

    Training examples whose target horizon reaches into the validation period
    are removed, so target observations cannot overlap.
    """
    ordered = sorted(examples, key=lambda item: item.ts)
    if len(ordered) < 2:
        return ordered, [], ordered[-1].ts if ordered else None
    split = int(len(ordered) * fraction)
    split = min(max(split, 1), len(ordered) - 1)
    boundary_ts = ordered[split].ts
    train = [item for item in ordered if item.ts + float(max_horizon_s) <= boundary_ts]
    validation = [item for item in ordered if item.ts >= boundary_ts]
    if not train:
        # Small fixtures: keep at least one earlier example and drop overlap.
        earlier = [item for item in ordered if item.ts < boundary_ts]
        train = earlier[:1]
    return train, validation, boundary_ts
