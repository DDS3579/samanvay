"""Deterministic irrigation urgency engine (S-10).

The formula is the one in the project blueprint, Section 9.3:

    G = clamp((target - moisture) / (target - wilt), 0, 1)
    R = clamp(1 - time_to_critical_h / horizon_h, 0, 1)
    S = crop sensitivity (0-1)
    H = clamp(hours_since_watering / 24, 0, 1)
    U = gap_weight*G + ttc_weight*R + sens_weight*S + wait_weight*H
    U = U * discount  when rain probability > threshold and moisture > wilt + margin

Everything here is pure and deterministic. No clock is read, no database is
touched and no value is guessed. A component that cannot be calculated stays
unavailable, and the final score stays unavailable with it.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

# =====================================
# CONSTANTS
# =====================================

#: Fallback method name reported until S-17's forecaster exists.
METHOD_LINEAR_30M = "linear_30m_fallback"
SLOPE_UNIT = "percentage_points_per_hour"

DEFAULT_WINDOW_S = 30 * 60.0
DEFAULT_HORIZON_H = 12.0
DEFAULT_MIN_SAMPLES = 3
DEFAULT_MIN_SPAN_S = 5 * 60.0
METHOD_FORECAST_TTC = "forecast_ttc"

WEIGHT_KEYS = ("gap", "ttc", "sens", "wait")
WEIGHT_TOLERANCE = 1e-6

STATUS_SCORED = "scored"
STATUS_INSUFFICIENT = "insufficient_data"
STATUS_RESERVED = "reserved"

# Reason codes. The API returns these names verbatim.
MOISTURE_UNCALIBRATED = "MOISTURE_UNCALIBRATED"
MOISTURE_STALE = "MOISTURE_STALE"
MOISTURE_INVALID = "MOISTURE_INVALID"
MOISTURE_MISSING = "MOISTURE_MISSING"
NODE_OFFLINE = "NODE_OFFLINE"
INSUFFICIENT_TREND_HISTORY = "INSUFFICIENT_TREND_HISTORY"
TTC_UNAVAILABLE = "TTC_UNAVAILABLE"
TTC_NOT_PROJECTED = "TTC_NOT_PROJECTED"
SENSITIVITY_NOT_CONFIGURED = "SENSITIVITY_NOT_CONFIGURED"
WATERING_HISTORY_UNAVAILABLE = "WATERING_HISTORY_UNAVAILABLE"
WATERING_TIMESTAMP_INVALID = "WATERING_TIMESTAMP_INVALID"
INVALID_POLICY_CONFIGURATION = "INVALID_POLICY_CONFIGURATION"
RAIN_PROBABILITY_UNAVAILABLE = "RAIN_PROBABILITY_UNAVAILABLE"

INVALID_QUALITIES = frozenset({"missing", "out_of_range", "sensor_error"})


class UrgencyConfigError(ValueError):
    """A policy value cannot be used. The code names the exact problem."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# =====================================
# POLICY
# =====================================


@dataclass(frozen=True)
class Weights:
    gap: float
    ttc: float
    sens: float
    wait: float

    def as_dict(self) -> dict[str, float]:
        return {"gap": self.gap, "ttc": self.ttc, "sens": self.sens, "wait": self.wait}


@dataclass(frozen=True)
class RainPolicy:
    """Strict-greater comparison thresholds from the active pack."""

    probability_pct: float
    factor: float
    margin_pct: float

    def as_dict(self) -> dict[str, float]:
        return {
            "probability_pct": self.probability_pct,
            "factor": self.factor,
            "margin_pct": self.margin_pct,
        }


@dataclass(frozen=True)
class BandThresholds:
    """Upper bounds. A score below `low` is low urgency."""

    low: float
    moderate: float
    high: float

    def as_dict(self) -> dict[str, float]:
        return {"low": self.low, "moderate": self.moderate, "high": self.high}


@dataclass(frozen=True)
class ConsumerPolicy:
    consumer_id: str
    label: str | None
    target: float | None
    critical: float | None
    wilt: float | None
    sensitivity: float | None
    enabled: bool
    errors: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.errors and None not in (
            self.target,
            self.critical,
            self.wilt,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "consumer_id": self.consumer_id,
            "label": self.label,
            "target": self.target,
            "critical": self.critical,
            "wilt": self.wilt,
            "sensitivity": self.sensitivity,
            "enabled": self.enabled,
            "errors": list(self.errors),
        }


@dataclass(frozen=True)
class UrgencyPolicy:
    pack: str
    consumers: dict[str, ConsumerPolicy] = field(default_factory=dict)
    weights: Weights | None = None
    horizon_h: float = DEFAULT_HORIZON_H
    rain: RainPolicy | None = None
    bands: BandThresholds | None = None
    error: str | None = None
    source: str | None = None

    def consumer(self, consumer_id: str) -> ConsumerPolicy | None:
        return self.consumers.get(consumer_id)

    def as_dict(self) -> dict[str, Any]:
        return {
            "pack": self.pack,
            "source": self.source,
            "error": self.error,
            "weights": self.weights.as_dict() if self.weights else None,
            "horizon_h": self.horizon_h,
            "rain_discount": self.rain.as_dict() if self.rain else None,
            "bands": self.bands.as_dict() if self.bands else None,
            "consumers": [item.as_dict() for item in self.consumers.values()],
        }


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _percent(value: object) -> float | None:
    number = _number(value)
    if number is None or not 0.0 <= number <= 100.0:
        return None
    return number


def parse_weights(values: object) -> Weights:
    """Validate the four pack weights. No fallback values are used."""
    if not isinstance(values, Mapping):
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION, "policy.weights is missing or is not a mapping."
        )
    keys = set(values.keys())
    missing = [key for key in WEIGHT_KEYS if key not in keys]
    if missing:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION,
            f"policy.weights is missing: {', '.join(missing)}.",
        )
    unexpected = sorted(str(key) for key in keys if key not in WEIGHT_KEYS)
    if unexpected:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION,
            f"policy.weights has unsupported keys: {', '.join(unexpected)}.",
        )
    numbers: dict[str, float] = {}
    for key in WEIGHT_KEYS:
        number = _number(values[key])
        if number is None or number < 0.0:
            raise UrgencyConfigError(
                INVALID_POLICY_CONFIGURATION,
                f"policy.weights.{key} must be a non-negative number, got {values[key]!r}.",
            )
        numbers[key] = number
    total = sum(numbers.values())
    if abs(total - 1.0) > WEIGHT_TOLERANCE:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION,
            f"policy.weights must sum to 1, got {total:.12g}.",
        )
    return Weights(**numbers)


def parse_rain_policy(values: object) -> RainPolicy | None:
    """Parse `policy.rain_discount`. Absent configuration means unavailable."""
    if values is None:
        return None
    if not isinstance(values, Mapping):
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION, "policy.rain_discount is not a mapping."
        )
    probability = _percent(values.get("probability"))
    factor = _number(values.get("factor"))
    margin = _number(values.get("margin"))
    if probability is None:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION,
            "policy.rain_discount.probability must be a percentage between 0 and 100.",
        )
    if factor is None or not 0.0 <= factor <= 1.0:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION,
            "policy.rain_discount.factor must be a number between 0 and 1.",
        )
    if margin is None or margin < 0.0:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION,
            "policy.rain_discount.margin must be a non-negative number.",
        )
    return RainPolicy(probability_pct=probability, factor=factor, margin_pct=margin)


def parse_bands(values: object) -> BandThresholds | None:
    """Parse optional `policy.urgency_bands` upper bounds."""
    if values is None:
        return None
    if not isinstance(values, Mapping):
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION, "policy.urgency_bands is not a mapping."
        )
    parsed: dict[str, float] = {}
    for key in ("low", "moderate", "high"):
        number = _number(values.get(key))
        if number is None or not 0.0 <= number <= 1.0:
            raise UrgencyConfigError(
                INVALID_POLICY_CONFIGURATION,
                f"policy.urgency_bands.{key} must be between 0 and 1.",
            )
        parsed[key] = number
    if not parsed["low"] < parsed["moderate"] < parsed["high"]:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION,
            "policy.urgency_bands must increase: low < moderate < high.",
        )
    return BandThresholds(**parsed)


def _parse_horizon(policy: Mapping[str, Any]) -> float:
    ttc = policy.get("ttc")
    raw: object = None
    if isinstance(ttc, Mapping):
        raw = ttc.get("horizon_h")
    if raw is None:
        raw = policy.get("ttc_horizon_h")
    if raw is None:
        return DEFAULT_HORIZON_H
    number = _number(raw)
    if number is None or number <= 0.0:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION, "policy.ttc.horizon_h must be greater than zero."
        )
    return number


def _parse_consumer(raw: object) -> ConsumerPolicy:
    if not isinstance(raw, Mapping):
        return ConsumerPolicy(
            consumer_id="",
            label=None,
            target=None,
            critical=None,
            wilt=None,
            sensitivity=None,
            enabled=False,
            errors=("consumer entry is not a mapping",),
        )
    consumer_id = str(raw.get("id") or "").strip()
    errors: list[str] = []
    if not consumer_id:
        errors.append("consumer has no id")
    target = _percent(raw.get("target"))
    critical = _percent(raw.get("critical"))
    wilt = _percent(raw.get("wilt"))
    sensitivity = _number(raw.get("sensitivity"))
    for name, value in (("target", target), ("critical", critical), ("wilt", wilt)):
        if value is None:
            errors.append(f"{name} is missing or outside 0-100")
    if target is not None and wilt is not None and target <= wilt:
        errors.append("target must be greater than wilt")
    if sensitivity is not None and not 0.0 <= sensitivity <= 1.0:
        errors.append("sensitivity is outside 0-1")
        sensitivity = None
    return ConsumerPolicy(
        consumer_id=consumer_id,
        label=str(raw.get("label")) if raw.get("label") is not None else None,
        target=target,
        critical=critical,
        wilt=wilt,
        sensitivity=sensitivity,
        enabled=bool(raw.get("enabled", True)),
        errors=tuple(errors),
    )


def load_urgency_policy_data(
    data: object, *, pack: str, source: str | None = None
) -> UrgencyPolicy:
    """Validate pack data. Never raises; a broken policy carries `error`."""
    source = source or f"packs/{pack}.yaml"
    if not isinstance(data, Mapping):
        return UrgencyPolicy(pack=pack, error="Pack data is not a mapping.", source=source)

    consumers: dict[str, ConsumerPolicy] = {}
    raw_consumers = data.get("consumers")
    if not isinstance(raw_consumers, list):
        return UrgencyPolicy(
            pack=pack, error="Pack has no consumers list.", source=source
        )
    for entry in raw_consumers:
        consumer = _parse_consumer(entry)
        if not consumer.consumer_id:
            return UrgencyPolicy(
                pack=pack,
                error="A consumer entry has no id.",
                source=source,
            )
        if consumer.consumer_id in consumers:
            return UrgencyPolicy(
                pack=pack,
                error=f"Duplicate consumer id: {consumer.consumer_id}.",
                source=source,
            )
        consumers[consumer.consumer_id] = consumer

    policy = data.get("policy")
    policy = policy if isinstance(policy, Mapping) else {}
    try:
        weights = parse_weights(policy.get("weights"))
        rain = parse_rain_policy(policy.get("rain_discount"))
        bands = parse_bands(policy.get("urgency_bands"))
        horizon = _parse_horizon(policy)
    except UrgencyConfigError as exc:
        return UrgencyPolicy(pack=pack, consumers=consumers, error=exc.message, source=source)

    return UrgencyPolicy(
        pack=pack,
        consumers=consumers,
        weights=weights,
        horizon_h=horizon,
        rain=rain,
        bands=bands,
        source=source,
    )


# =====================================
# COMPONENTS
# =====================================


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return min(high, max(low, value))


def moisture_gap(target: float, wilt: float, moisture: float) -> float:
    """G. Validate the thresholds; do not silently repair a broken pack."""
    if not target > wilt:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION,
            f"target ({target}) must be greater than wilt ({wilt}).",
        )
    return clamp((target - moisture) / (target - wilt))


def sensitivity_component(sensitivity: float) -> float:
    if not math.isfinite(sensitivity) or not 0.0 <= sensitivity <= 1.0:
        raise UrgencyConfigError(
            SENSITIVITY_NOT_CONFIGURED,
            f"sensitivity must be between 0 and 1, got {sensitivity!r}.",
        )
    return float(sensitivity)


def wait_component(hours_since_watering: float) -> float:
    if not math.isfinite(hours_since_watering) or hours_since_watering < 0.0:
        raise UrgencyConfigError(
            WATERING_TIMESTAMP_INVALID,
            f"hours_since_watering must be zero or positive, got {hours_since_watering!r}.",
        )
    return clamp(hours_since_watering / 24.0)


def last_watering_component(hours_since_watering: float) -> float:
    """Alias kept explicit for readability in reports."""
    return wait_component(hours_since_watering)


def ttc_component(ttc_hours: float | None, horizon_h: float) -> float | None:
    """R. `None` when no crossing is projected inside the horizon."""
    if ttc_hours is None:
        return None
    if not math.isfinite(horizon_h) or horizon_h <= 0.0:
        raise UrgencyConfigError(
            INVALID_POLICY_CONFIGURATION, "TTC horizon must be greater than zero."
        )
    return clamp(1.0 - ttc_hours / horizon_h)


@dataclass(frozen=True)
class MoistureSample:
    """One calibrated, valid soil-moisture reading."""

    ts: float
    value: float


@dataclass(frozen=True)
class SlopeFit:
    sample_count: int
    observation_start: float | None
    observation_end: float | None
    slope_pct_per_hour: float | None
    reason: str | None

    @property
    def available(self) -> bool:
        return self.slope_pct_per_hour is not None


def fit_slope(
    samples: Iterable[MoistureSample],
    *,
    window_end: float,
    window_s: float = DEFAULT_WINDOW_S,
    min_samples: int = DEFAULT_MIN_SAMPLES,
    min_span_s: float = DEFAULT_MIN_SPAN_S,
) -> SlopeFit:
    """Timestamp-aware least-squares slope in percentage points per hour.

    Duplicate timestamps are collapsed to the last value. Out-of-order input is
    sorted. A sample outside the window or with a non-finite value is dropped,
    never converted to zero.
    """
    window_start = window_end - window_s
    by_timestamp: dict[float, float] = {}
    for sample in samples:
        if not math.isfinite(sample.ts) or not math.isfinite(sample.value):
            continue
        if sample.ts < window_start or sample.ts > window_end:
            continue
        by_timestamp[sample.ts] = sample.value

    points = sorted(by_timestamp.items())
    if len(points) < min_samples:
        return SlopeFit(
            sample_count=len(points),
            observation_start=points[0][0] if points else None,
            observation_end=points[-1][0] if points else None,
            slope_pct_per_hour=None,
            reason=INSUFFICIENT_TREND_HISTORY,
        )
    span = points[-1][0] - points[0][0]
    if span < min_span_s:
        return SlopeFit(
            sample_count=len(points),
            observation_start=points[0][0],
            observation_end=points[-1][0],
            slope_pct_per_hour=None,
            reason=INSUFFICIENT_TREND_HISTORY,
        )

    count = float(len(points))
    mean_t = sum(ts for ts, _ in points) / count
    mean_v = sum(value for _, value in points) / count
    variance = sum((ts - mean_t) ** 2 for ts, _ in points)
    if variance == 0.0:
        slope = 0.0
    else:
        covariance = sum((ts - mean_t) * (value - mean_v) for ts, value in points)
        slope = (covariance / variance) * 3600.0
    return SlopeFit(
        sample_count=len(points),
        observation_start=points[0][0],
        observation_end=points[-1][0],
        slope_pct_per_hour=slope,
        reason=None,
    )


def time_to_critical(
    moisture: float, critical: float, slope_pct_per_hour: float
) -> tuple[float | None, str | None]:
    """Hours until the critical threshold, or the honest reason for no value."""
    if moisture <= critical:
        return 0.0, "already_critical"
    if not math.isfinite(slope_pct_per_hour):
        return None, TTC_UNAVAILABLE
    if slope_pct_per_hour >= 0.0:
        return None, TTC_NOT_PROJECTED
    return (moisture - critical) / abs(slope_pct_per_hour), None


def urgency_band(score: float | None, bands: BandThresholds | None) -> str | None:
    """Map a score to a configured band. No band without pack thresholds."""
    if score is None or bands is None:
        return None
    if score < bands.low:
        return "low"
    if score < bands.moderate:
        return "moderate"
    if score < bands.high:
        return "high"
    return "critical"


# =====================================
# INPUTS AND RESULT
# =====================================


@dataclass(frozen=True)
class MoistureObservation:
    value: float | None
    unit: str
    quality: str
    calibrated: bool
    received_at: float | None
    calibration_id: str | None = None
    calibration_version: int | None = None


@dataclass(frozen=True)
class WateringEvent:
    completed_at: float
    command_id: str
    evidence: str = "command_ack_done"


@dataclass(frozen=True)
class RainObservation:
    probability_pct: float
    source: str
    observed_at: float


@dataclass(frozen=True)
class ForecastTtcInput:
    """Result of the S-17 forecasting service for one farm.

    The urgency engine consumes only a fresh, valid forecast TTC. An
    unavailable forecast is kept explicit and never becomes zero.
    """

    available: bool
    ttc_hours: float | None = None
    model: str | None = None
    status: str | None = None
    reason: str | None = None
    source: str = "forecast_service"
    generated_at: float | None = None
    valid: bool = True
    stale: bool = False
    sample_count: int = 0


@dataclass(frozen=True)
class Component:
    value: float | None
    weight: float | None
    reason: str | None = None

    @property
    def available(self) -> bool:
        return self.value is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "value": None if self.value is None else round(self.value, 6),
            "weight": self.weight,
            "available": self.available,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class TrendResult:
    sample_count: int
    observation_start: float | None
    observation_end: float | None
    slope_pct_per_hour: float | None
    ttc_hours: float | None
    reason: str | None
    ttc_reason: str | None
    method: str = METHOD_LINEAR_30M
    source: str | None = None
    model: str | None = None
    forecast_generated_at: float | None = None

    @property
    def available(self) -> bool:
        return self.ttc_hours is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "window_s": DEFAULT_WINDOW_S,
            "available": self.available,
            "reason": self.reason if not self.available else None,
            "ttc_reason": self.ttc_reason,
            "sample_count": self.sample_count,
            "observation_start": (
                None if self.observation_start is None else int(self.observation_start)
            ),
            "observation_end": (
                None if self.observation_end is None else int(self.observation_end)
            ),
            "slope": (
                None
                if self.slope_pct_per_hour is None
                else round(self.slope_pct_per_hour, 6)
            ),
            "slope_unit": SLOPE_UNIT,
            "ttc_hours": None if self.ttc_hours is None else round(self.ttc_hours, 6),
            "source": self.source,
            "model": self.model,
            "forecast_generated_at": (
                None
                if self.forecast_generated_at is None
                else int(self.forecast_generated_at)
            ),
        }


@dataclass(frozen=True)
class RainResult:
    policy: RainPolicy | None
    rain: RainObservation | None
    adjusted: bool
    score_before: float | None
    score_after: float | None
    probability_met: bool | None
    moisture_met: bool | None
    reason: str | None
    unavailable_reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "available": self.rain is not None and self.policy is not None,
            "applied": self.adjusted,
            "reason": self.reason,
            "unavailable_reason": self.unavailable_reason,
            "probability_pct": (
                None if self.rain is None else round(self.rain.probability_pct, 2)
            ),
            "source": None if self.rain is None else self.rain.source,
            "observed_at": None if self.rain is None else int(self.rain.observed_at),
            "discount": self.policy.as_dict() if self.policy else None,
            "probability_condition_met": self.probability_met,
            "moisture_condition_met": self.moisture_met,
            "score_before": (
                None if self.score_before is None else round(self.score_before, 6)
            ),
            "score_after": (
                None if self.score_after is None else round(self.score_after, 6)
            ),
        }


@dataclass(frozen=True)
class UrgencyResult:
    node_id: str
    deployment_status: str
    status: str
    score: float | None
    band: str | None
    components: dict[str, Component]
    reasons: list[str]
    policy: UrgencyPolicy
    consumer: ConsumerPolicy | None
    moisture: MoistureObservation | None
    trend: TrendResult | None
    watering: dict[str, Any] | None
    rain: RainResult
    provenance: str
    generated_at: float

    @property
    def available(self) -> bool:
        return self.status == STATUS_SCORED and self.score is not None

    def as_dict(self) -> dict[str, Any]:
        consumer = self.consumer
        return {
            "node_id": self.node_id,
            "node_type": "farm",
            "deployment_status": self.deployment_status,
            "status": self.status,
            "score": None if self.score is None else round(self.score, 6),
            "band": self.band,
            "components": {
                name: component.as_dict()
                for name, component in self.components.items()
            },
            "reasons": list(self.reasons),
            "policy": {
                "pack": self.policy.pack,
                "target": None if consumer is None else consumer.target,
                "critical": None if consumer is None else consumer.critical,
                "wilt": None if consumer is None else consumer.wilt,
                "sensitivity": None if consumer is None else consumer.sensitivity,
                "horizon_h": self.policy.horizon_h,
                "weights": self.policy.weights.as_dict() if self.policy.weights else None,
                "bands": self.policy.bands.as_dict() if self.policy.bands else None,
            },
            "moisture": None
            if self.moisture is None
            else {
                "value": self.moisture.value,
                "unit": self.moisture.unit,
                "quality": self.moisture.quality,
                "calibrated": self.moisture.calibrated,
                "received_at": None
                if self.moisture.received_at is None
                else int(self.moisture.received_at),
                "calibration_id": self.moisture.calibration_id,
                "calibration_version": self.moisture.calibration_version,
            },
            "trend": None if self.trend is None else self.trend.as_dict(),
            "watering": self.watering,
            "rain": self.rain.as_dict(),
            "provenance": self.provenance,
            "generated_at": int(self.generated_at),
        }


def _unavailable_result(
    *,
    node_id: str,
    deployment_status: str,
    policy: UrgencyPolicy,
    consumer: ConsumerPolicy | None,
    moisture: MoistureObservation | None,
    trend: TrendResult | None,
    watering: dict[str, Any] | None,
    rain: RainResult,
    reasons: Sequence[str],
    provenance: str,
    generated_at: float,
    components: dict[str, Component] | None = None,
) -> UrgencyResult:
    return UrgencyResult(
        node_id=node_id,
        deployment_status=deployment_status,
        status=STATUS_INSUFFICIENT,
        score=None,
        band=None,
        components=components or {},
        reasons=list(dict.fromkeys(reasons)),
        policy=policy,
        consumer=consumer,
        moisture=moisture,
        trend=trend,
        watering=watering,
        rain=rain,
        provenance=provenance,
        generated_at=generated_at,
    )


def _empty_rain(
    policy: UrgencyPolicy,
    observation: RainObservation | None,
    unavailable_reason: str | None = None,
) -> RainResult:
    return RainResult(
        policy=policy.rain,
        rain=observation,
        adjusted=False,
        score_before=None,
        score_after=None,
        probability_met=None,
        moisture_met=None,
        reason=RAIN_PROBABILITY_UNAVAILABLE if observation is None else None,
        unavailable_reason=unavailable_reason,
    )


def evaluate_urgency(
    *,
    node_id: str,
    deployment_status: str,
    node_online: bool,
    now: float,
    moisture: MoistureObservation,
    samples: Iterable[MoistureSample] = (),
    watering: WateringEvent | None = None,
    rain: RainObservation | None = None,
    policy: UrgencyPolicy,
    provenance: str = "unknown",
    forecast: ForecastTtcInput | None = None,
    rain_unavailable_reason: str | None = None,
) -> UrgencyResult:
    """Calculate one farm's urgency from explicit, already-fetched inputs."""
    empty_rain = _empty_rain(policy, rain, rain_unavailable_reason)
    consumer = policy.consumer(node_id)

    if deployment_status == "reserved":
        # A reserved slot is not deployed. It gets no score and no zero.
        return UrgencyResult(
            node_id=node_id,
            deployment_status=deployment_status,
            status=STATUS_RESERVED,
            score=None,
            band=None,
            components={},
            reasons=["RESERVED"],
            policy=policy,
            consumer=consumer,
            moisture=None,
            trend=None,
            watering=None,
            rain=empty_rain,
            provenance=provenance,
            generated_at=now,
        )

    if policy.error is not None:
        return _unavailable_result(
            node_id=node_id,
            deployment_status=deployment_status,
            policy=policy,
            consumer=consumer,
            moisture=moisture,
            trend=None,
            watering=None,
            rain=empty_rain,
            reasons=[INVALID_POLICY_CONFIGURATION],
            provenance=provenance,
            generated_at=now,
        )

    if consumer is None:
        return _unavailable_result(
            node_id=node_id,
            deployment_status=deployment_status,
            policy=policy,
            consumer=None,
            moisture=moisture,
            trend=None,
            watering=None,
            rain=empty_rain,
            reasons=[INVALID_POLICY_CONFIGURATION],
            provenance=provenance,
            generated_at=now,
        )

    if consumer.errors:
        return _unavailable_result(
            node_id=node_id,
            deployment_status=deployment_status,
            policy=policy,
            consumer=consumer,
            moisture=moisture,
            trend=None,
            watering=None,
            rain=empty_rain,
            reasons=[INVALID_POLICY_CONFIGURATION],
            provenance=provenance,
            generated_at=now,
        )

    weights = policy.weights
    if weights is None:
        return _unavailable_result(
            node_id=node_id,
            deployment_status=deployment_status,
            policy=policy,
            consumer=consumer,
            moisture=moisture,
            trend=None,
            watering=None,
            rain=empty_rain,
            reasons=[INVALID_POLICY_CONFIGURATION],
            provenance=provenance,
            generated_at=now,
        )

    reasons: list[str] = []
    components: dict[str, Component] = {
        "gap": Component(None, weights.gap),
        "ttc": Component(None, weights.ttc),
        "sensitivity": Component(None, weights.sens),
        "wait": Component(None, weights.wait),
    }

    if not node_online:
        reasons.append(NODE_OFFLINE)

    # --- moisture -------------------------------------------------------
    value = moisture.value
    if value is None:
        reasons.append(MOISTURE_MISSING)
    elif not moisture.calibrated:
        reasons.append(MOISTURE_UNCALIBRATED)
    elif moisture.quality in INVALID_QUALITIES:
        reasons.append(MOISTURE_INVALID)
    elif moisture.quality == "stale":
        reasons.append(MOISTURE_STALE)
    elif not math.isfinite(value):
        reasons.append(MOISTURE_INVALID)

    # Every available component is still reported when another one is missing.
    if value is not None and moisture.calibrated and moisture.quality == "valid":
        components["gap"] = Component(
            moisture_gap(consumer.target, consumer.wilt, value), weights.gap
        )

    # --- sensitivity ----------------------------------------------------
    if consumer.sensitivity is None:
        reasons.append(SENSITIVITY_NOT_CONFIGURED)
    else:
        components["sensitivity"] = Component(
            sensitivity_component(consumer.sensitivity), weights.sens
        )

    # --- watering -------------------------------------------------------
    watering_payload: dict[str, Any] | None = None
    if watering is None:
        reasons.append(WATERING_HISTORY_UNAVAILABLE)
    else:
        elapsed_h = (now - watering.completed_at) / 3600.0
        watering_payload = {
            "available": True,
            "completed_at": int(watering.completed_at),
            "hours_since": round(elapsed_h, 6),
            "evidence": watering.evidence,
            "command_id": watering.command_id,
        }
        if elapsed_h < 0.0:
            reasons.append(WATERING_TIMESTAMP_INVALID)
        else:
            components["wait"] = Component(wait_component(elapsed_h), weights.wait)

    # --- trend and time to critical ------------------------------------
    trend: TrendResult | None = None
    if value is not None and value <= consumer.critical:
        # Already at or below the critical threshold: no slope is needed.
        trend = TrendResult(
            sample_count=0,
            observation_start=None,
            observation_end=None,
            slope_pct_per_hour=None,
            ttc_hours=0.0,
            reason=None,
            ttc_reason="already_critical",
        )
        components["ttc"] = Component(ttc_component(0.0, policy.horizon_h), weights.ttc)
    elif forecast is not None:
        # S-17 forecasting service is authoritative when it is available.
        # An unavailable forecast follows the existing insufficient-data path;
        # it is never converted to zero and never replaced by another estimate.
        if (
            forecast.available
            and forecast.valid
            and not forecast.stale
            and forecast.ttc_hours is not None
            and math.isfinite(forecast.ttc_hours)
            and forecast.ttc_hours >= 0.0
        ):
            ttc = float(forecast.ttc_hours)
            trend = TrendResult(
                sample_count=forecast.sample_count,
                observation_start=None,
                observation_end=None,
                slope_pct_per_hour=None,
                ttc_hours=ttc,
                reason=None,
                ttc_reason=forecast.reason,
                method=METHOD_FORECAST_TTC,
                source=forecast.source,
                model=forecast.model,
                forecast_generated_at=forecast.generated_at,
            )
            components["ttc"] = Component(
                ttc_component(ttc, policy.horizon_h), weights.ttc
            )
        else:
            reason_code = forecast.reason or TTC_UNAVAILABLE
            if forecast.stale and forecast.reason is None:
                reason_code = "FORECAST_STALE"
            trend = TrendResult(
                sample_count=forecast.sample_count,
                observation_start=None,
                observation_end=None,
                slope_pct_per_hour=None,
                ttc_hours=None,
                reason=reason_code,
                ttc_reason=reason_code,
                method=METHOD_FORECAST_TTC,
                source=forecast.source,
                model=forecast.model,
                forecast_generated_at=forecast.generated_at,
            )
            reasons.append(TTC_UNAVAILABLE)
            if reason_code in (
                "INSUFFICIENT_DRYING_HISTORY",
                "OBSERVATIONS_TOO_CLOSE_TO_M_MIN",
                "INSUFFICIENT_DATA",
                "NO_MOISTURE_OBSERVATIONS",
                "INSUFFICIENT_TREND_HISTORY",
            ):
                reasons.append(INSUFFICIENT_TREND_HISTORY)
            if reason_code != TTC_UNAVAILABLE:
                reasons.append(reason_code)
    else:
        fit = fit_slope(samples, window_end=now)
        if fit.slope_pct_per_hour is None:
            reasons.append(INSUFFICIENT_TREND_HISTORY)
            trend = TrendResult(
                sample_count=fit.sample_count,
                observation_start=fit.observation_start,
                observation_end=fit.observation_end,
                slope_pct_per_hour=None,
                ttc_hours=None,
                reason=fit.reason or INSUFFICIENT_TREND_HISTORY,
                ttc_reason=INSUFFICIENT_TREND_HISTORY,
            )
        else:
            ttc, ttc_reason = time_to_critical(
                value if value is not None else consumer.critical,
                consumer.critical,
                fit.slope_pct_per_hour,
            )
            trend = TrendResult(
                sample_count=fit.sample_count,
                observation_start=fit.observation_start,
                observation_end=fit.observation_end,
                slope_pct_per_hour=fit.slope_pct_per_hour,
                ttc_hours=ttc,
                reason=None if ttc is not None else ttc_reason,
                ttc_reason=ttc_reason,
            )
            if ttc is None:
                reasons.append(ttc_reason or TTC_UNAVAILABLE)
            else:
                components["ttc"] = Component(
                    ttc_component(ttc, policy.horizon_h), weights.ttc
                )

    if reasons:
        return _unavailable_result(
            node_id=node_id,
            deployment_status=deployment_status,
            policy=policy,
            consumer=consumer,
            moisture=moisture,
            trend=trend,
            watering=watering_payload,
            rain=empty_rain,
            reasons=reasons,
            provenance=provenance,
            generated_at=now,
            components=components,
        )

    score_before = (
        weights.gap * components["gap"].value  # type: ignore[operator]
        + weights.ttc * components["ttc"].value  # type: ignore[operator]
        + weights.sens * components["sensitivity"].value  # type: ignore[operator]
        + weights.wait * components["wait"].value  # type: ignore[operator]
    )

    rain_result = RainResult(
        policy=policy.rain,
        rain=rain,
        adjusted=False,
        score_before=score_before,
        score_after=score_before,
        probability_met=None,
        moisture_met=None,
        reason=RAIN_PROBABILITY_UNAVAILABLE if rain is None else None,
        unavailable_reason=(
            rain_unavailable_reason if rain is None else None
        ),
    )
    score = score_before
    if rain is not None and policy.rain is not None and value is not None:
        probability_met = rain.probability_pct > policy.rain.probability_pct
        moisture_met = value > consumer.wilt + policy.rain.margin_pct
        applied = probability_met and moisture_met
        if applied:
            score = score_before * policy.rain.factor
        rain_result = RainResult(
            policy=policy.rain,
            rain=rain,
            adjusted=applied,
            score_before=score_before,
            score_after=score,
            probability_met=probability_met,
            moisture_met=moisture_met,
            reason=None,
        )

    return UrgencyResult(
        node_id=node_id,
        deployment_status=deployment_status,
        status=STATUS_SCORED,
        score=clamp(score),
        band=urgency_band(score, policy.bands),
        components=components,
        reasons=[],
        policy=policy,
        consumer=consumer,
        moisture=moisture,
        trend=trend,
        watering=watering_payload,
        rain=rain_result,
        provenance=provenance,
        generated_at=now,
    )
