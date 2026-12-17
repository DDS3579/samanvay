"""Feature engineering for the S-17 forecaster.

Design rules
------------
- Every feature uses only observations whose timestamp is at or before the
  prediction timestamp. Future rows are never read.
- Time-based slopes use actual timestamps, not row counts.
- Smoothing is a causal exponential moving average (EMA, alpha=0.3). Missing
  or invalid observations return no smoothed value and never become zero.
- Missing environmental readings stay missing. The training preprocessor
  records a missing indicator for every feature and learns median imputation
  from training data only.
- Rain probability is a schema feature for S-19. Before a trustworthy weather
  provider exists it stays unavailable (``None``) and is excluded from the
  active model schema. It is never replaced by 0%.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

FEATURE_SCHEMA_VERSION = "1.0.0"

BASE_FEATURES: tuple[str, ...] = (
    "smoothed_moisture",
    "moisture_slope_15m",
    "moisture_slope_30m",
    "moisture_slope_60m",
    "air_temperature_c",
    "humidity_pct",
    "soil_temperature_c",
    "hour_sin",
    "hour_cos",
    "minutes_since_watering",
)

RAIN_PROBABILITY_FEATURE = "rain_probability_6h"

#: Active schema until S-19 supplies a trustworthy weather provider.
FEATURE_NAMES_NO_RAIN: tuple[str, ...] = BASE_FEATURES
#: Future schema with rain probability.
FEATURE_NAMES_WITH_RAIN: tuple[str, ...] = (*BASE_FEATURES, RAIN_PROBABILITY_FEATURE)

DEFAULT_EMA_ALPHA = 0.3
DEFAULT_EMA_GAP_RESET_S = 2 * 3600.0
DEFAULT_ENV_MAX_AGE_S = 30 * 60.0
SLOPE_WINDOWS_S: dict[str, float] = {
    "moisture_slope_15m": 15 * 60.0,
    "moisture_slope_30m": 30 * 60.0,
    "moisture_slope_60m": 60 * 60.0,
}
MOISTURE_MIN_PCT = 0.0
MOISTURE_MAX_PCT = 100.0
ENV_RANGES: dict[str, tuple[float, float]] = {
    "air_temperature_c": (-10.0, 60.0),
    "humidity_pct": (0.0, 100.0),
    "soil_temperature_c": (-10.0, 60.0),
}
RAIN_PROBABILITY_RANGE = (0.0, 100.0)


@dataclass(frozen=True)
class Observation:
    """One timestamped farm observation row.

    ``soil_moisture_pct`` is the calibrated estimate in percent. Invalid,
    uncalibrated, stale or missing rows keep their timestamp so gaps stay
    visible; they are simply not eligible for training or prediction.
    """

    ts: float
    soil_moisture_pct: float | None = None
    quality: str = "valid"
    calibrated: bool = True
    air_temperature_c: float | None = None
    humidity_pct: float | None = None
    soil_temperature_c: float | None = None
    rainfall_mm_per_hour: float | None = None
    irrigation_on: bool = False
    rain_probability_pct: float | None = None


@dataclass(frozen=True)
class FeatureRow:
    ts: float
    current_moisture: float
    features: dict[str, float | None]
    missing: tuple[str, ...] = ()
    farm_id: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts,
            "farm_id": self.farm_id,
            "current_moisture": self.current_moisture,
            "features": dict(self.features),
            "missing": list(self.missing),
        }


@dataclass(frozen=True)
class PredictionFeatures:
    ts: float
    last_valid_ts: float | None
    last_valid_moisture: float | None
    features: dict[str, float | None]
    missing: tuple[str, ...]
    rain_probability_available: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts,
            "last_valid_ts": self.last_valid_ts,
            "last_valid_moisture": self.last_valid_moisture,
            "features": dict(self.features),
            "missing": list(self.missing),
            "rain_probability_available": self.rain_probability_available,
        }


def feature_names(include_rain: bool = False) -> tuple[str, ...]:
    """Return the exact ordered feature schema for a model variant."""
    return FEATURE_NAMES_WITH_RAIN if include_rain else FEATURE_NAMES_NO_RAIN


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def valid_moisture(value: object) -> float | None:
    number = _finite(value)
    if number is None or not MOISTURE_MIN_PCT <= number <= MOISTURE_MAX_PCT:
        return None
    return number


def _valid_environment(name: str, value: object) -> float | None:
    number = _finite(value)
    low, high = ENV_RANGES[name]
    if number is None or not low <= number <= high:
        return None
    return number


def observation_eligible(observation: Observation) -> bool:
    """True only for a calibrated, valid, in-range moisture reading."""
    if not observation.calibrated:
        return False
    if observation.quality != "valid":
        return False
    return valid_moisture(observation.soil_moisture_pct) is not None


def causal_smoothed_series(
    observations: Sequence[Observation],
    *,
    alpha: float = DEFAULT_EMA_ALPHA,
    gap_reset_s: float = DEFAULT_EMA_GAP_RESET_S,
) -> list[float | None]:
    """Causal EMA aligned to the sorted observations.

    Only valid calibrated observations update the EMA. Invalid observations
    yield ``None`` and never reset or fill the value. A gap longer than
    ``gap_reset_s`` restarts the EMA from the next valid value.
    """
    if not 0.0 < alpha <= 1.0:
        raise ValueError("alpha must be in (0, 1].")
    ordered = sorted(observations, key=lambda item: item.ts)
    output: list[float | None] = []
    state: float | None = None
    last_valid_ts: float | None = None
    for observation in ordered:
        if not observation_eligible(observation):
            output.append(None)
            continue
        value = float(observation.soil_moisture_pct)  # type: ignore[arg-type]
        if state is None or (
            last_valid_ts is not None and observation.ts - last_valid_ts > gap_reset_s
        ):
            state = value
        else:
            state = alpha * value + (1.0 - alpha) * state
        last_valid_ts = observation.ts
        output.append(state)
    return output


def timestamp_slope(
    points: Iterable[tuple[float, float]],
    *,
    end_ts: float,
    window_s: float,
) -> float | None:
    """Least-squares moisture slope in percentage points per hour.

    Points are filtered to ``[end_ts - window_s, end_ts]``. Duplicate
    timestamps collapse to the last value. The result is ``None`` when fewer
    than two distinct timestamps exist or the span is zero.
    """
    if not math.isfinite(end_ts) or not math.isfinite(window_s) or window_s <= 0:
        return None
    start = end_ts - window_s
    by_ts: dict[float, float] = {}
    for ts, value in points:
        if not math.isfinite(ts) or not math.isfinite(value):
            continue
        if ts < start or ts > end_ts:
            continue
        by_ts[ts] = value
    ordered = sorted(by_ts.items())
    if len(ordered) < 2:
        return None
    span = ordered[-1][0] - ordered[0][0]
    if span <= 0.0:
        return None
    count = float(len(ordered))
    mean_t = sum(ts for ts, _ in ordered) / count
    mean_v = sum(v for _, v in ordered) / count
    variance = sum((ts - mean_t) ** 2 for ts, _ in ordered)
    if variance <= 0.0:
        return None
    covariance = sum((ts - mean_t) * (v - mean_v) for ts, v in ordered)
    return (covariance / variance) * 3600.0


def hour_encoding(ts: float) -> tuple[float, float]:
    """Cyclical hour-of-day encoding from an epoch timestamp (UTC)."""
    seconds = ts % 86400.0
    angle = 2.0 * math.pi * (seconds / 86400.0)
    return math.sin(angle), math.cos(angle)


def minutes_since_watering(
    ts: float, watering_completed_timestamps: Sequence[float]
) -> float | None:
    """Minutes since the latest verified watering completion at or before ``ts``.

    Future watering is never used. No verified completion returns ``None``.
    """
    completed = [
        float(item)
        for item in watering_completed_timestamps
        if item is not None and math.isfinite(float(item)) and float(item) <= ts
    ]
    if not completed:
        return None
    elapsed = ts - max(completed)
    return elapsed / 60.0 if elapsed >= 0.0 else None


def _env_trackers(
    observation: Observation, state: dict[str, tuple[float, float]]
) -> None:
    for name in ("air_temperature_c", "humidity_pct", "soil_temperature_c"):
        value = _valid_environment(name, getattr(observation, name))
        if value is not None:
            state[name] = (observation.ts, value)


def _env_feature(
    state: Mapping[str, tuple[float, float]], name: str, ts: float, max_age_s: float
) -> float | None:
    item = state.get(name)
    if item is None:
        return None
    stamp, value = item
    if ts - stamp < 0.0 or ts - stamp > max_age_s:
        return None
    return value


def extract_feature_rows(
    observations: Sequence[Observation],
    *,
    watering_completed_timestamps: Sequence[float] = (),
    include_rain: bool = False,
    farm_id: str = "",
    alpha: float = DEFAULT_EMA_ALPHA,
    gap_reset_s: float = DEFAULT_EMA_GAP_RESET_S,
    env_max_age_s: float = DEFAULT_ENV_MAX_AGE_S,
) -> list[FeatureRow]:
    """Build one feature row for every eligible observation.

    The function processes rows in timestamp order and keeps only past state,
    so a row never sees a later reading. Invalid rows preserve gaps and are
    not returned as samples.
    """
    ordered = sorted(observations, key=lambda item: item.ts)
    smoothed = causal_smoothed_series(ordered, alpha=alpha, gap_reset_s=gap_reset_s)
    names = feature_names(include_rain)
    env_state: dict[str, tuple[float, float]] = {}
    valid_points: list[tuple[float, float]] = []
    rows: list[FeatureRow] = []
    for index, observation in enumerate(ordered):
        _env_trackers(observation, env_state)
        if not observation_eligible(observation):
            continue
        value = float(observation.soil_moisture_pct)  # type: ignore[arg-type]
        valid_points.append((observation.ts, value))
        ts = observation.ts
        sin_value, cos_value = hour_encoding(ts)
        features: dict[str, float | None] = {
            "smoothed_moisture": smoothed[index],
            "moisture_slope_15m": timestamp_slope(
                valid_points, end_ts=ts, window_s=SLOPE_WINDOWS_S["moisture_slope_15m"]
            ),
            "moisture_slope_30m": timestamp_slope(
                valid_points, end_ts=ts, window_s=SLOPE_WINDOWS_S["moisture_slope_30m"]
            ),
            "moisture_slope_60m": timestamp_slope(
                valid_points, end_ts=ts, window_s=SLOPE_WINDOWS_S["moisture_slope_60m"]
            ),
            "air_temperature_c": _env_feature(
                env_state, "air_temperature_c", ts, env_max_age_s
            ),
            "humidity_pct": _env_feature(env_state, "humidity_pct", ts, env_max_age_s),
            "soil_temperature_c": _env_feature(
                env_state, "soil_temperature_c", ts, env_max_age_s
            ),
            "hour_sin": sin_value,
            "hour_cos": cos_value,
            "minutes_since_watering": minutes_since_watering(
                ts, watering_completed_timestamps
            ),
        }
        if include_rain:
            rain = observation.rain_probability_pct
            features[RAIN_PROBABILITY_FEATURE] = (
                float(rain)
                if _finite(rain) is not None
                and RAIN_PROBABILITY_RANGE[0] <= float(rain) <= RAIN_PROBABILITY_RANGE[1]
                else None
            )
        missing = tuple(name for name in names if features.get(name) is None)
        rows.append(
            FeatureRow(
                ts=ts,
                current_moisture=value,
                features={name: features.get(name) for name in names},
                missing=missing,
                farm_id=farm_id,
            )
        )
    return rows


def extract_prediction_features(
    observations: Sequence[Observation],
    *,
    prediction_ts: float,
    watering_completed_timestamps: Sequence[float] = (),
    include_rain: bool = False,
    rain_probability_pct: float | None = None,
    alpha: float = DEFAULT_EMA_ALPHA,
    gap_reset_s: float = DEFAULT_EMA_GAP_RESET_S,
    env_max_age_s: float = DEFAULT_ENV_MAX_AGE_S,
) -> PredictionFeatures:
    """Build one feature vector at ``prediction_ts`` from past rows only."""
    if not math.isfinite(prediction_ts):
        raise ValueError("prediction_ts must be finite.")
    past = sorted(
        (item for item in observations if item.ts <= prediction_ts),
        key=lambda item: item.ts,
    )
    names = feature_names(include_rain)
    smoothed = causal_smoothed_series(past, alpha=alpha, gap_reset_s=gap_reset_s)
    valid_rows = [
        (index, observation)
        for index, observation in enumerate(past)
        if observation_eligible(observation)
    ]
    env_state: dict[str, tuple[float, float]] = {}
    for observation in past:
        _env_trackers(observation, env_state)
    valid_points = [
        (item.ts, float(item.soil_moisture_pct))  # type: ignore[arg-type]
        for _, item in valid_rows
    ]
    last_valid_ts: float | None = None
    last_valid_moisture: float | None = None
    smoothed_value: float | None = None
    if valid_rows:
        index, observation = valid_rows[-1]
        last_valid_ts = observation.ts
        last_valid_moisture = float(observation.soil_moisture_pct)  # type: ignore[arg-type]
        smoothed_value = smoothed[index]
    sin_value, cos_value = hour_encoding(prediction_ts)
    features: dict[str, float | None] = {
        "smoothed_moisture": smoothed_value,
        "moisture_slope_15m": timestamp_slope(
            valid_points,
            end_ts=prediction_ts,
            window_s=SLOPE_WINDOWS_S["moisture_slope_15m"],
        ),
        "moisture_slope_30m": timestamp_slope(
            valid_points,
            end_ts=prediction_ts,
            window_s=SLOPE_WINDOWS_S["moisture_slope_30m"],
        ),
        "moisture_slope_60m": timestamp_slope(
            valid_points,
            end_ts=prediction_ts,
            window_s=SLOPE_WINDOWS_S["moisture_slope_60m"],
        ),
        "air_temperature_c": _env_feature(
            env_state, "air_temperature_c", prediction_ts, env_max_age_s
        ),
        "humidity_pct": _env_feature(
            env_state, "humidity_pct", prediction_ts, env_max_age_s
        ),
        "soil_temperature_c": _env_feature(
            env_state, "soil_temperature_c", prediction_ts, env_max_age_s
        ),
        "hour_sin": sin_value,
        "hour_cos": cos_value,
        "minutes_since_watering": minutes_since_watering(
            prediction_ts, watering_completed_timestamps
        ),
    }
    rain_available = False
    if include_rain:
        rain = _finite(rain_probability_pct)
        if rain is not None and RAIN_PROBABILITY_RANGE[0] <= rain <= RAIN_PROBABILITY_RANGE[1]:
            features[RAIN_PROBABILITY_FEATURE] = rain
            rain_available = True
        else:
            features[RAIN_PROBABILITY_FEATURE] = None
    missing = tuple(name for name in names if features.get(name) is None)
    return PredictionFeatures(
        ts=prediction_ts,
        last_valid_ts=last_valid_ts,
        last_valid_moisture=last_valid_moisture,
        features={name: features.get(name) for name in names},
        missing=missing,
        rain_probability_available=rain_available,
    )


# =====================================
# PREPROCESSING (fit on training data only)
# =====================================


@dataclass
class FeaturePreprocessor:
    """Median imputation + standardisation + explicit missing indicators.

    The parameters are learned on training rows only. Missing values are
    never disguised as sensor readings: each imputed feature carries a
    companion ``<name>__missing`` indicator set to 1.
    """

    feature_names: tuple[str, ...]
    medians: dict[str, float] = field(default_factory=dict)
    means: dict[str, float] = field(default_factory=dict)
    stds: dict[str, float] = field(default_factory=dict)
    indicator_names: tuple[str, ...] = ()

    @property
    def input_width(self) -> int:
        return len(self.feature_names) + len(self.indicator_names)

    def fit(self, rows: Sequence[Mapping[str, float | None]]) -> FeaturePreprocessor:
        if not rows:
            raise ValueError("Cannot fit the preprocessor without training rows.")
        self.medians = {}
        self.means = {}
        self.stds = {}
        self.indicator_names = tuple(
            f"{name}__missing" for name in self.feature_names
        )
        matrix = _raw_matrix(rows, self.feature_names)
        for column, name in enumerate(self.feature_names):
            values = matrix[:, column]
            present = values[~np.isnan(values)]
            median = float(np.median(present)) if present.size else 0.0
            self.medians[name] = median
            filled = np.where(np.isnan(values), median, values)
            mean = float(np.mean(filled))
            std = float(np.std(filled))
            self.means[name] = mean
            self.stds[name] = std if std > 1e-12 else 1.0
        return self

    def transform(self, rows: Sequence[Mapping[str, float | None]]) -> np.ndarray:
        if not self.medians:
            raise ValueError("Preprocessor is not fitted.")
        matrix = _raw_matrix(rows, self.feature_names)
        filled = np.empty_like(matrix)
        indicators = np.zeros((len(rows), len(self.feature_names)), dtype=float)
        for column, name in enumerate(self.feature_names):
            values = matrix[:, column]
            missing_mask = np.isnan(values)
            indicators[:, column] = missing_mask.astype(float)
            median = self.medians[name]
            filled[:, column] = (
                (np.where(missing_mask, median, values) - self.means[name])
                / self.stds[name]
            )
        return np.hstack([filled, indicators])

    def transform_dict(self, features: Mapping[str, float | None]) -> np.ndarray:
        return self.transform([features])

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": FEATURE_SCHEMA_VERSION,
            "method": "training_median_imputation_then_standard_scaling",
            "missing_indicators": True,
            "feature_names": list(self.feature_names),
            "medians": dict(self.medians),
            "means": dict(self.means),
            "stds": dict(self.stds),
            "indicator_names": list(self.indicator_names),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> FeaturePreprocessor:
        names = tuple(str(item) for item in payload.get("feature_names", []))
        if not names:
            raise ValueError("Preprocessor metadata has no feature names.")
        return cls(
            feature_names=names,
            medians={k: float(v) for k, v in dict(payload.get("medians", {})).items()},
            means={k: float(v) for k, v in dict(payload.get("means", {})).items()},
            stds={k: float(v) for k, v in dict(payload.get("stds", {})).items()},
            indicator_names=tuple(
                str(item) for item in payload.get("indicator_names", [])
            )
            or tuple(f"{name}__missing" for name in names),
        )


def _raw_matrix(
    rows: Sequence[Mapping[str, float | None]], names: Sequence[str]
) -> np.ndarray:
    matrix = np.full((len(rows), len(names)), np.nan, dtype=float)
    for row_index, row in enumerate(rows):
        for column, name in enumerate(names):
            value = _finite(row.get(name))
            if value is not None:
                matrix[row_index, column] = value
    return matrix


def imputation_summary(preprocessor: FeaturePreprocessor) -> dict[str, Any]:
    """Documented summary of learned imputation parameters."""
    return {
        "method": "training_median",
        "missing_indicators": True,
        "scaling": "standard_scaling_fit_on_training",
        "medians": dict(preprocessor.medians),
        "means": dict(preprocessor.means),
        "stds": dict(preprocessor.stds),
    }
