"""Calibration mathematics, validation and quality classification."""

from __future__ import annotations

import pytest

from backend.app.calibration import (
    FRESHNESS_THRESHOLD_S,
    QUALITY_MISSING,
    QUALITY_OUT_OF_RANGE,
    QUALITY_SENSOR_ERROR,
    QUALITY_STALE,
    QUALITY_UNCALIBRATED,
    QUALITY_VALID,
    CalibrationError,
    CalibrationValues,
    apply_calibration,
    apply_freshness,
    assess_measurement,
    calculate_reservoir_level,
    calculate_soil_moisture,
    reports_sensor_error,
    validate_parameters,
    validate_reservoir_references,
    validate_soil_references,
)

SOIL = {"dry_reference_raw": 3200.0, "wet_reference_raw": 1300.0}
REVERSED = {"dry_reference_raw": 1300.0, "wet_reference_raw": 3200.0}
RESERVOIR = {"empty_distance_cm": 38.0, "full_distance_cm": 22.0}


def soil_revision(parameters=SOIL, version: int = 1) -> CalibrationValues:
    return CalibrationValues(
        calibration_id=f"cal-farm_a-soil_moisture-v{version}",
        version=version,
        sensor="soil_moisture",
        method="two_point_linear_adc",
        parameters=parameters,
    )


def level_revision(parameters=RESERVOIR) -> CalibrationValues:
    return CalibrationValues(
        calibration_id="cal-reservoir-reservoir_level-v1",
        version=1,
        sensor="reservoir_level",
        method="two_point_distance_cm",
        parameters=parameters,
    )


# =====================================
# SOIL MOISTURE MATHEMATICS
# =====================================


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (3200, 0.0),  # dry reference
        (1300, 100.0),  # wet reference
        (2250, 50.0),  # midpoint
        (2310, 46.84),
    ],
)
def test_soil_conversion_dry_to_wet(raw, expected):
    assert calculate_soil_moisture(raw, 3200, 1300) == expected


def test_soil_conversion_supports_reverse_adc_direction():
    # This probe reads a higher ADC count when wet.
    assert calculate_soil_moisture(1300, 1300, 3200) == 0.0
    assert calculate_soil_moisture(3200, 1300, 3200) == 100.0
    assert calculate_soil_moisture(2250, 1300, 3200) == 50.0


def test_soil_conversion_clamps_below_zero():
    assert calculate_soil_moisture(4000, 3200, 1300) == 0.0


def test_soil_conversion_clamps_above_hundred():
    assert calculate_soil_moisture(500, 3200, 1300) == 100.0


def test_soil_identical_references_are_rejected():
    with pytest.raises(CalibrationError) as info:
        calculate_soil_moisture(2000, 2500, 2500)
    assert info.value.code == "identical_references"


@pytest.mark.parametrize("raw", [-1, 4096])
def test_soil_raw_outside_adc_range_is_rejected(raw):
    with pytest.raises(CalibrationError) as info:
        calculate_soil_moisture(raw, 3200, 1300)
    assert info.value.code == "raw_out_of_range"


@pytest.mark.parametrize("dry,wet", [(-1, 1300), (4095, 4096), (3200, 5000)])
def test_soil_reference_outside_adc_range_is_rejected(dry, wet):
    with pytest.raises(CalibrationError) as info:
        validate_soil_references(dry, wet)
    assert info.value.code == "raw_out_of_range"


def test_soil_non_integer_reference_is_rejected():
    with pytest.raises(CalibrationError) as info:
        validate_soil_references(3200.5, 1300)
    assert info.value.code == "invalid_reference"


# =====================================
# RESERVOIR MATHEMATICS
# =====================================


@pytest.mark.parametrize(
    ("distance", "expected"),
    [
        (22.0, 100.0),  # full reference
        (38.0, 0.0),  # empty reference
        (30.0, 50.0),  # intermediate
        (35.0, 18.75),
    ],
)
def test_reservoir_level_conversion(distance, expected):
    assert calculate_reservoir_level(distance, 38, 22) == expected


def test_reservoir_conversion_clamps():
    assert calculate_reservoir_level(20.0, 38, 22) == 100.0
    assert calculate_reservoir_level(45.0, 38, 22) == 0.0


def test_reservoir_distance_outside_sensor_range_is_rejected():
    with pytest.raises(CalibrationError) as info:
        calculate_reservoir_level(10.0, 38, 22)
    assert info.value.code == "raw_out_of_range"


def test_reservoir_identical_references_are_rejected():
    with pytest.raises(CalibrationError) as info:
        validate_reservoir_references(30.0, 30.0)
    assert info.value.code == "identical_references"


def test_reservoir_reversed_references_are_rejected():
    with pytest.raises(CalibrationError) as info:
        validate_reservoir_references(22.0, 38.0)
    assert info.value.code == "reversed_references"


# =====================================
# PARAMETER VALIDATION
# =====================================


def test_validate_parameters_accepts_known_sensor():
    validate_parameters("soil_moisture", SOIL)
    validate_parameters("reservoir_level", RESERVOIR)


def test_validate_parameters_reports_missing_fields():
    with pytest.raises(CalibrationError) as info:
        validate_parameters("soil_moisture", {"dry_reference_raw": 3200})
    assert info.value.code == "missing_parameters"
    assert "wet_reference_raw" in info.value.message


def test_validate_parameters_rejects_unknown_sensor():
    with pytest.raises(CalibrationError) as info:
        validate_parameters("pressure", SOIL)
    assert info.value.code == "unsupported_sensor"


def test_apply_calibration_uses_the_revision_sensor():
    assert apply_calibration("soil_moisture", 2250, SOIL) == 50.0
    assert apply_calibration("reservoir_level", 30, RESERVOIR) == 50.0
    with pytest.raises(CalibrationError):
        apply_calibration("unknown", 1, SOIL)


# =====================================
# QUALITY CLASSIFICATION
# =====================================


def test_calibrated_soil_measurement_is_valid():
    result = assess_measurement(
        node_type="farm",
        metric="soil_raw",
        raw=2310,
        raw_unit="adc",
        calibration=soil_revision(),
    )
    assert result.quality == QUALITY_VALID
    assert result.calibrated is True
    assert result.value == 46.84
    assert result.unit == "%"
    assert result.raw == 2310
    assert result.raw_unit == "adc"
    assert result.calibration_id == "cal-farm_a-soil_moisture-v1"
    assert result.calibration_version == 1


def test_uncalibrated_soil_keeps_the_raw_value():
    result = assess_measurement(
        node_type="farm", metric="soil_raw", raw=2310, raw_unit="adc"
    )
    assert result.quality == QUALITY_UNCALIBRATED
    assert result.calibrated is False
    assert result.value == 2310
    assert result.unit == "adc"
    assert result.reason == "no_active_calibration"


def test_missing_reading_is_never_zero():
    result = assess_measurement(
        node_type="farm", metric="soil_raw", raw=None, raw_unit="adc"
    )
    assert result.quality == QUALITY_MISSING
    assert result.value is None
    assert result.calibrated is False
    assert result.reason == "not_reported"


def test_missing_reading_with_reported_error_is_missing():
    result = assess_measurement(
        node_type="farm",
        metric="soil_raw",
        raw=None,
        raw_unit="adc",
        errors=["soil"],
    )
    assert result.quality == QUALITY_MISSING
    assert result.value is None
    assert result.reason == "sensor_error_reported"


def test_value_with_reported_error_is_sensor_error():
    result = assess_measurement(
        node_type="farm",
        metric="soil_raw",
        raw=2310,
        raw_unit="adc",
        errors=["soil_raw"],
    )
    assert result.quality == QUALITY_SENSOR_ERROR
    assert result.calibrated is False


def test_out_of_range_distance_is_classified():
    result = assess_measurement(
        node_type="reservoir",
        metric="dist_cm",
        raw=10.0,
        raw_unit="cm",
        calibration=level_revision(),
    )
    assert result.quality == QUALITY_OUT_OF_RANGE
    assert result.calibrated is False
    assert result.reason == "raw_below_sensor_min"


def test_non_calibratable_metric_is_valid_without_calibration():
    result = assess_measurement(
        node_type="farm", metric="soil_temp_c", raw=24.1, raw_unit="C"
    )
    assert result.quality == QUALITY_VALID
    assert result.calibrated is False
    assert result.value == 24.1


def test_staleness_is_a_function_of_age_not_of_the_sensor():
    assert apply_freshness(QUALITY_VALID, None, FRESHNESS_THRESHOLD_S) == (
        QUALITY_VALID,
        None,
    )
    assert apply_freshness(QUALITY_VALID, None, FRESHNESS_THRESHOLD_S + 1) == (
        QUALITY_STALE,
        "stale_telemetry",
    )
    assert apply_freshness(QUALITY_UNCALIBRATED, "no_active_calibration", 120) == (
        QUALITY_STALE,
        "stale_telemetry",
    )
    assert apply_freshness(QUALITY_MISSING, "not_reported", 120) == (
        QUALITY_MISSING,
        "not_reported",
    )


def test_error_tokens_match_metric_or_sensor_names():
    assert reports_sensor_error("humidity_pct", ["dht"]) is True
    assert reports_sensor_error("dist_cm", ["Ultrasonic"]) is True
    assert reports_sensor_error("soil_raw", []) is False
    assert reports_sensor_error("lux", ["dht"]) is False
