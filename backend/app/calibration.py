"""Sensor calibration, measurement conversion and data-quality rules.

This module is pure: no database, no I/O. It defines the two supported
calibration methods, their validation rules and the quality classification.

Principles
----------
- A raw measurement always stays a raw measurement.
- A calibrated value is always an estimate derived from a stored calibration
  revision. It is never presented as a measured engineering value.
- Missing and invalid readings are never converted to zero.
- Staleness is a function of time, not of the sensor. It does not prove that an
  actuator stopped.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

# Telemetry freshness threshold defined by contract v1.0 (section 3.6) and
# reused by the S-07 preflight checks.
FRESHNESS_THRESHOLD_S = 60.0

# Quality statuses. These are the stored and reported vocabulary.
QUALITY_VALID = "valid"
QUALITY_UNCALIBRATED = "uncalibrated"
QUALITY_STALE = "stale"
QUALITY_MISSING = "missing"
QUALITY_OUT_OF_RANGE = "out_of_range"
QUALITY_SENSOR_ERROR = "sensor_error"

QUALITY_STATUSES: tuple[str, ...] = (
    QUALITY_VALID,
    QUALITY_UNCALIBRATED,
    QUALITY_STALE,
    QUALITY_MISSING,
    QUALITY_OUT_OF_RANGE,
    QUALITY_SENSOR_ERROR,
)


class CalibrationError(ValueError):
    """A calibration definition or conversion is not usable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# =====================================
# SENSOR SPECIFICATIONS
# =====================================


@dataclass(frozen=True)
class SensorSpec:
    """One calibratable sensor, exactly as contract v1.0 defines it."""

    sensor: str
    node_type: str
    metric: str
    method: str
    raw_unit: str
    output_unit: str
    raw_min: float
    raw_max: float
    parameters: tuple[str, ...]
    description: str

    def as_dict(self) -> dict[str, object]:
        return {
            "sensor": self.sensor,
            "node_type": self.node_type,
            "metric": self.metric,
            "method": self.method,
            "raw_unit": self.raw_unit,
            "output_unit": self.output_unit,
            "raw_min": self.raw_min,
            "raw_max": self.raw_max,
            "parameters": list(self.parameters),
            "description": self.description,
        }


SOIL_MOISTURE = SensorSpec(
    sensor="soil_moisture",
    node_type="farm",
    metric="soil_raw",
    method="two_point_linear_adc",
    raw_unit="adc",
    output_unit="%",
    raw_min=0.0,
    raw_max=4095.0,
    parameters=("dry_reference_raw", "wet_reference_raw"),
    description=(
        "Two-point linear calibration of a capacitive soil moisture probe. "
        "The result is a calibrated sensor-derived estimate of volumetric "
        "moisture, not laboratory soil water content."
    ),
)

RESERVOIR_LEVEL = SensorSpec(
    sensor="reservoir_level",
    node_type="reservoir",
    metric="dist_cm",
    method="two_point_distance_cm",
    raw_unit="cm",
    output_unit="%",
    raw_min=20.0,
    raw_max=400.0,
    parameters=("empty_distance_cm", "full_distance_cm"),
    description=(
        "Two-point distance calibration of an ultrasonic level sensor. "
        "The result is a percentage of the measured level range, not a "
        "percentage of tank volume."
    ),
)

SENSORS: dict[str, SensorSpec] = {
    SOIL_MOISTURE.sensor: SOIL_MOISTURE,
    RESERVOIR_LEVEL.sensor: RESERVOIR_LEVEL,
}

SENSOR_BY_METRIC: dict[tuple[str, str], SensorSpec] = {
    (spec.node_type, spec.metric): spec for spec in SENSORS.values()
}

# Sensors that can report their own failure, keyed by metric. The node sends a
# metric name or a sensor name in the telemetry `err` list.
ERROR_TOKENS: dict[str, tuple[str, ...]] = {
    "soil_raw": ("soil", "soil_raw", "soil_moisture", "adc"),
    "soil_temp_c": ("soil_temp", "soil_temp_c", "ds18b20", "soil"),
    "air_temp_c": ("air_temp_c", "air_temp", "dht", "dht22"),
    "humidity_pct": ("humidity_pct", "humidity", "dht", "dht22"),
    "dist_cm": ("dist_cm", "dist", "ultrasonic", "jsn", "level"),
    "lux": ("lux", "bh1750", "light"),
    "rain_raw": ("rain", "rain_raw"),
}


def sensor_for(node_type: str, metric: str) -> SensorSpec | None:
    return SENSOR_BY_METRIC.get((node_type, metric))


def supported_sensors(node_type: str) -> list[SensorSpec]:
    return [spec for spec in SENSORS.values() if spec.node_type == node_type]


# =====================================
# VALIDATION
# =====================================


def _check_raw_range(spec: SensorSpec, value: float) -> None:
    if value < spec.raw_min or value > spec.raw_max:
        raise CalibrationError(
            "raw_out_of_range",
            f"{spec.metric}={value} is outside the supported sensor range "
            f"{spec.raw_min:g} to {spec.raw_max:g} {spec.raw_unit}.",
        )


def validate_soil_references(dry_reference_raw: float, wet_reference_raw: float) -> None:
    """Check the dry and wet ADC references of a soil moisture probe."""
    for name, value in (
        ("dry_reference_raw", dry_reference_raw),
        ("wet_reference_raw", wet_reference_raw),
    ):
        if float(value) != float(int(value)):
            raise CalibrationError(
                "invalid_reference", f"{name} must be a whole ADC count, got {value!r}."
            )
        _check_raw_range(SOIL_MOISTURE, float(value))

    if float(dry_reference_raw) == float(wet_reference_raw):
        raise CalibrationError(
            "identical_references",
            "dry_reference_raw and wet_reference_raw must differ. "
            "An identical pair cannot define a range.",
        )


def validate_reservoir_references(
    empty_distance_cm: float, full_distance_cm: float
) -> None:
    """Check the empty and full distance references of a level sensor."""
    _check_raw_range(RESERVOIR_LEVEL, float(empty_distance_cm))
    _check_raw_range(RESERVOIR_LEVEL, float(full_distance_cm))

    if float(empty_distance_cm) == float(full_distance_cm):
        raise CalibrationError(
            "identical_references",
            "empty_distance_cm and full_distance_cm must differ. "
            "An identical pair cannot define a level range.",
        )

    if float(empty_distance_cm) < float(full_distance_cm):
        raise CalibrationError(
            "reversed_references",
            "empty_distance_cm must be greater than full_distance_cm. "
            "The sensor reads a larger distance when the reservoir is empty.",
        )


# =====================================
# CONVERSION
# =====================================


def _clamp_percentage(value: float) -> float:
    return round(min(100.0, max(0.0, value)), 2)


def calculate_soil_moisture(
    raw_value: float, dry_reference_raw: float, wet_reference_raw: float
) -> float:
    """Convert one raw ADC count to a calibrated moisture estimate in percent.

    The formula works for sensors whose ADC value rises or falls with moisture.
    The direction comes from the two reference points, so no sensor is assumed
    to behave like another.
    """
    validate_soil_references(dry_reference_raw, wet_reference_raw)
    _check_raw_range(SOIL_MOISTURE, float(raw_value))
    span = float(wet_reference_raw) - float(dry_reference_raw)
    percentage = ((float(raw_value) - float(dry_reference_raw)) / span) * 100.0
    return _clamp_percentage(percentage)


def calculate_reservoir_level(
    distance_cm: float, empty_distance_cm: float, full_distance_cm: float
) -> float:
    """Convert one distance in cm to a calibrated level percentage."""
    validate_reservoir_references(empty_distance_cm, full_distance_cm)
    _check_raw_range(RESERVOIR_LEVEL, float(distance_cm))
    span = float(empty_distance_cm) - float(full_distance_cm)
    percentage = ((float(empty_distance_cm) - float(distance_cm)) / span) * 100.0
    return _clamp_percentage(percentage)


def apply_calibration(
    sensor: str,
    raw_value: float,
    parameters: Mapping[str, float],
) -> float:
    """Apply a stored calibration revision to one raw value."""
    if sensor == SOIL_MOISTURE.sensor:
        return calculate_soil_moisture(
            raw_value,
            float(parameters["dry_reference_raw"]),
            float(parameters["wet_reference_raw"]),
        )
    if sensor == RESERVOIR_LEVEL.sensor:
        return calculate_reservoir_level(
            raw_value,
            float(parameters["empty_distance_cm"]),
            float(parameters["full_distance_cm"]),
        )
    raise CalibrationError("unsupported_sensor", f"Sensor {sensor!r} has no calibration method.")


def validate_parameters(sensor: str, parameters: Mapping[str, float]) -> None:
    """Validate a parameter set before it is stored."""
    spec = SENSORS.get(sensor)
    if spec is None:
        raise CalibrationError(
            "unsupported_sensor", f"Sensor {sensor!r} is not supported by this backend."
        )
    missing = [name for name in spec.parameters if name not in parameters]
    if missing:
        raise CalibrationError(
            "missing_parameters",
            f"Sensor {sensor!r} needs: {', '.join(missing)}.",
        )
    unknown = [name for name in parameters if name not in spec.parameters]
    if unknown:
        raise CalibrationError(
            "unknown_parameters",
            f"Sensor {sensor!r} does not use: {', '.join(sorted(unknown))}.",
        )
    if sensor == SOIL_MOISTURE.sensor:
        validate_soil_references(
            parameters["dry_reference_raw"], parameters["wet_reference_raw"]
        )
    elif sensor == RESERVOIR_LEVEL.sensor:
        validate_reservoir_references(
            parameters["empty_distance_cm"], parameters["full_distance_cm"]
        )


# =====================================
# QUALITY CLASSIFICATION
# =====================================


@dataclass(frozen=True)
class CalibrationValues:
    """The calibration revision that applies to one measurement."""

    calibration_id: str
    version: int
    sensor: str
    method: str
    parameters: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class MeasurementAssessment:
    """One measurement plus its provenance. Nothing here is inferred later."""

    metric: str
    raw: float | None
    raw_unit: str
    value: float | None
    unit: str
    quality: str
    calibrated: bool = False
    calibrated_value: float | None = None
    calibrated_unit: str | None = None
    calibration_id: str | None = None
    calibration_version: int | None = None
    reason: str | None = None

    @property
    def is_usable(self) -> bool:
        return self.quality in (QUALITY_VALID, QUALITY_UNCALIBRATED, QUALITY_STALE)


def reports_sensor_error(metric: str, errors: Iterable[str]) -> bool:
    """True when the node's `err` list names this metric or its sensor."""
    tokens = ERROR_TOKENS.get(metric, (metric,))
    reported = {str(item).strip().lower() for item in errors or ()}
    return any(token in reported for token in tokens)


def assess_measurement(
    *,
    node_type: str,
    metric: str,
    raw: float | None,
    raw_unit: str,
    errors: Iterable[str] = (),
    calibration: CalibrationValues | None = None,
    age_seconds: float | None = 0.0,
) -> MeasurementAssessment:
    """Classify one raw measurement. Deterministic and side-effect free.

    Order of checks:
    1. no raw value -> MISSING (never zero)
    2. outside the contract sensor range -> OUT_OF_RANGE
    3. node reported a sensor error -> SENSOR_ERROR
    4. calibratable sensor with no active revision -> UNCALIBRATED
    5. calibrated sensor -> VALID with the estimate
    6. old data -> STALE (when the caller supplies the age)
    """
    detected_error = reports_sensor_error(metric, errors)
    spec = sensor_for(node_type, metric)

    if raw is None:
        return MeasurementAssessment(
            metric=metric,
            raw=None,
            raw_unit=raw_unit,
            value=None,
            unit=raw_unit,
            quality=QUALITY_MISSING,
            reason="sensor_error_reported" if detected_error else "not_reported",
        )

    if spec is not None and not (spec.raw_min <= float(raw) <= spec.raw_max):
        return MeasurementAssessment(
            metric=metric,
            raw=float(raw),
            raw_unit=raw_unit,
            value=float(raw),
            unit=raw_unit,
            quality=QUALITY_OUT_OF_RANGE,
            reason=(
                "raw_below_sensor_min"
                if float(raw) < spec.raw_min
                else "raw_above_sensor_max"
            ),
        )

    if detected_error:
        return MeasurementAssessment(
            metric=metric,
            raw=float(raw),
            raw_unit=raw_unit,
            value=float(raw),
            unit=raw_unit,
            quality=QUALITY_SENSOR_ERROR,
            reason="node_reported_sensor_error",
        )

    if spec is None:
        # Already an engineering value, for example temperature or humidity.
        return MeasurementAssessment(
            metric=metric,
            raw=float(raw),
            raw_unit=raw_unit,
            value=float(raw),
            unit=raw_unit,
            quality=QUALITY_VALID,
        )

    if calibration is None:
        return MeasurementAssessment(
            metric=metric,
            raw=float(raw),
            raw_unit=raw_unit,
            value=float(raw),
            unit=raw_unit,
            quality=QUALITY_UNCALIBRATED,
            reason="no_active_calibration",
        )

    try:
        estimate = apply_calibration(calibration.sensor, float(raw), calibration.parameters)
    except CalibrationError as exc:
        return MeasurementAssessment(
            metric=metric,
            raw=float(raw),
            raw_unit=raw_unit,
            value=float(raw),
            unit=raw_unit,
            quality=QUALITY_UNCALIBRATED,
            reason=f"calibration_invalid:{exc.code}",
        )

    return MeasurementAssessment(
        metric=metric,
        raw=float(raw),
        raw_unit=raw_unit,
        value=estimate,
        unit=spec.output_unit,
        quality=QUALITY_VALID,
        calibrated=True,
        calibrated_value=estimate,
        calibrated_unit=spec.output_unit,
        calibration_id=calibration.calibration_id,
        calibration_version=calibration.version,
    )


def apply_freshness(
    quality: str, reason: str | None, age_seconds: float | None
) -> tuple[str, str | None]:
    """Add staleness at read time. Stored history keeps its ingest status."""
    if age_seconds is None or age_seconds <= FRESHNESS_THRESHOLD_S:
        return quality, reason
    if quality in (QUALITY_VALID, QUALITY_UNCALIBRATED):
        return QUALITY_STALE, "stale_telemetry"
    return quality, reason
