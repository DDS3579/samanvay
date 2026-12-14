"""S-10 urgency engine: formula, trend fallback, eligibility and policy rules.

All tests are pure or fixture-based. No live MQTT broker, hardware or database
is used in this file.
"""

from __future__ import annotations

import copy

import pytest

from backend.app.engine import urgency as engine
from backend.app.engine.urgency import (
    INSUFFICIENT_TREND_HISTORY,
    INVALID_POLICY_CONFIGURATION,
    MOISTURE_INVALID,
    MOISTURE_MISSING,
    MOISTURE_STALE,
    MOISTURE_UNCALIBRATED,
    NODE_OFFLINE,
    RAIN_PROBABILITY_UNAVAILABLE,
    SENSITIVITY_NOT_CONFIGURED,
    STATUS_INSUFFICIENT,
    STATUS_RESERVED,
    STATUS_SCORED,
    TTC_NOT_PROJECTED,
    WATERING_HISTORY_UNAVAILABLE,
    WATERING_TIMESTAMP_INVALID,
    MoistureObservation,
    MoistureSample,
    RainObservation,
    WateringEvent,
    fit_slope,
    load_urgency_policy_data,
    time_to_critical,
    urgency_band,
)

PACK_DATA = {
    "consumers": [
        {
            "id": "farm_a",
            "target": 60,
            "critical": 25,
            "wilt": 25,
            "sensitivity": 0.5,
        },
        {
            "id": "farm_b",
            "target": 60,
            "critical": 25,
            "wilt": 25,
            "sensitivity": 0.5,
        },
    ],
    "policy": {
        "weights": {"gap": 0.40, "ttc": 0.30, "sens": 0.20, "wait": 0.10},
        "rain_discount": {"probability": 60, "factor": 0.5, "margin": 10},
        "ttc": {"horizon_h": 12},
        "urgency_bands": {"low": 0.4, "moderate": 0.7, "high": 0.9},
    },
}


def policy_data(**changes):
    data = copy.deepcopy(PACK_DATA)
    for key, value in changes.items():
        data[key] = value
    return data


def make_policy(**changes) -> engine.UrgencyPolicy:
    return load_urgency_policy_data(policy_data(**changes), pack="irrigation")


def base_kwargs(**overrides):
    """A complete, scorable input set at moisture 42.5 and a -6 point/hour slope."""
    values = dict(
        node_id="farm_a",
        deployment_status="active",
        node_online=True,
        now=10_000.0,
        moisture=MoistureObservation(42.5, "%", "valid", True, 9_990.0),
        samples=(
            MoistureSample(10_000.0 - 1800, 45.5),
            MoistureSample(10_000.0 - 900, 44.0),
            MoistureSample(10_000.0, 42.5),
        ),
        watering=WateringEvent(completed_at=10_000.0 - 12 * 3600, command_id="c-1"),
        rain=None,
        policy=make_policy(),
        provenance="sim",
    )
    values.update(overrides)
    return values


# =====================================
# A. MOISTURE GAP
# =====================================


def test_gap_is_zero_at_and_above_target():
    assert engine.moisture_gap(60, 25, 60) == 0.0
    assert engine.moisture_gap(60, 25, 70) == 0.0


def test_gap_is_halfway_between_target_and_wilt():
    assert engine.moisture_gap(60, 25, 42.5) == pytest.approx(0.5)


def test_gap_is_one_at_and_below_wilt():
    assert engine.moisture_gap(60, 25, 25) == 1.0
    assert engine.moisture_gap(60, 25, 10) == 1.0


def test_target_must_be_greater_than_wilt():
    with pytest.raises(engine.UrgencyConfigError) as caught:
        engine.moisture_gap(25, 25, 10)
    assert caught.value.code == INVALID_POLICY_CONFIGURATION


# =====================================
# B. TIME TO CRITICAL
# =====================================


def test_ttc_component_is_zero_at_horizon():
    assert engine.ttc_component(12, 12) == 0.0
    assert engine.ttc_component(24, 12) == 0.0


def test_ttc_component_is_half_at_six_hours():
    assert engine.ttc_component(6, 12) == pytest.approx(0.5)


def test_ttc_component_is_one_at_zero_hours():
    assert engine.ttc_component(0, 12) == 1.0


def test_time_to_critical_handles_already_critical():
    ttc, reason = time_to_critical(20, 25, -2)
    assert ttc == 0.0
    assert reason == "already_critical"


def test_time_to_critical_uses_absolute_decline_rate():
    ttc, reason = time_to_critical(40, 25, -2.5)
    assert ttc == pytest.approx(6.0)
    assert reason is None


def test_stable_or_rising_moisture_has_no_projected_crossing():
    assert time_to_critical(40, 25, 0.0) == (None, TTC_NOT_PROJECTED)
    assert time_to_critical(40, 25, 1.5) == (None, TTC_NOT_PROJECTED)


# =====================================
# C. SENSITIVITY AND WAITING
# =====================================


def test_sensitivity_is_the_configured_value():
    assert engine.sensitivity_component(0.0) == 0.0
    assert engine.sensitivity_component(0.35) == 0.35
    assert engine.sensitivity_component(1.0) == 1.0


def test_sensitivity_outside_range_is_rejected():
    with pytest.raises(engine.UrgencyConfigError) as caught:
        engine.sensitivity_component(1.2)
    assert caught.value.code == SENSITIVITY_NOT_CONFIGURED


def test_wait_component_clamps_at_24_hours():
    assert engine.wait_component(0) == 0.0
    assert engine.wait_component(12) == pytest.approx(0.5)
    assert engine.wait_component(24) == 1.0
    assert engine.wait_component(48) == 1.0


def test_wait_component_rejects_negative_hours():
    with pytest.raises(engine.UrgencyConfigError) as caught:
        engine.wait_component(-1)
    assert caught.value.code == WATERING_TIMESTAMP_INVALID


# =====================================
# D. WEIGHTS AND FINAL SCORE
# =====================================


def test_final_score_uses_pack_weights():
    result = engine.evaluate_urgency(**base_kwargs())
    assert result.status == STATUS_SCORED
    assert result.components["gap"].value == pytest.approx(0.5)
    assert result.components["ttc"].value == pytest.approx(1 - (17.5 / 6) / 12)
    assert result.components["sensitivity"].value == pytest.approx(0.5)
    assert result.components["wait"].value == pytest.approx(0.5)
    expected = 0.4 * 0.5 + 0.3 * (1 - (17.5 / 6) / 12) + 0.2 * 0.5 + 0.1 * 0.5
    assert result.score == pytest.approx(expected)


def test_weights_come_from_the_pack_not_a_constant():
    data = policy_data()
    data["policy"]["weights"] = {"gap": 0.0, "ttc": 0.0, "sens": 1.0, "wait": 0.0}
    custom = load_urgency_policy_data(data, pack="irrigation")
    result = engine.evaluate_urgency(**base_kwargs(policy=custom))
    assert result.score == pytest.approx(0.5)


def test_weights_must_exist():
    data = policy_data()
    data["policy"]["weights"] = {"gap": 0.4, "ttc": 0.3, "sens": 0.3}
    policy = load_urgency_policy_data(data, pack="irrigation")
    assert policy.error is not None
    assert "wait" in policy.error


def test_weights_must_sum_to_one():
    with pytest.raises(engine.UrgencyConfigError):
        engine.parse_weights({"gap": 0.5, "ttc": 0.5, "sens": 0.5, "wait": 0.5})


def test_weights_must_be_non_negative():
    with pytest.raises(engine.UrgencyConfigError):
        engine.parse_weights({"gap": 1.2, "ttc": -0.1, "sens": 0.0, "wait": -0.1})


def test_weights_must_be_numeric():
    with pytest.raises(engine.UrgencyConfigError):
        engine.parse_weights({"gap": "high", "ttc": 0.3, "sens": 0.2, "wait": 0.1})


def test_unexpected_weight_keys_are_rejected():
    with pytest.raises(engine.UrgencyConfigError) as caught:
        engine.parse_weights(
            {"gap": 0.4, "ttc": 0.3, "sens": 0.2, "wait": 0.1, "extra": 0.0}
        )
    assert "extra" in caught.value.message


def test_weights_tolerance_accepts_float_rounding():
    weights = engine.parse_weights(
        {"gap": 0.1, "ttc": 0.2, "sens": 0.3, "wait": 0.4}
    )
    assert weights.wait == 0.4


def test_invalid_policy_blocks_the_score():
    data = policy_data()
    data["policy"]["weights"] = {"gap": 0.9, "ttc": 0.3, "sens": 0.2, "wait": 0.1}
    result = engine.evaluate_urgency(
        **base_kwargs(policy=load_urgency_policy_data(data, pack="irrigation"))
    )
    assert result.status == STATUS_INSUFFICIENT
    assert result.score is None
    assert INVALID_POLICY_CONFIGURATION in result.reasons


def test_invalid_thresholds_block_the_score():
    data = policy_data()
    data["consumers"][0]["target"] = 20
    data["consumers"][0]["wilt"] = 25
    result = engine.evaluate_urgency(
        **base_kwargs(policy=load_urgency_policy_data(data, pack="irrigation"))
    )
    assert result.score is None
    assert INVALID_POLICY_CONFIGURATION in result.reasons


def test_sensitivity_outside_range_in_pack_blocks_the_score():
    data = policy_data()
    data["consumers"][0]["sensitivity"] = 1.4
    result = engine.evaluate_urgency(
        **base_kwargs(policy=load_urgency_policy_data(data, pack="irrigation"))
    )
    assert result.score is None
    assert INVALID_POLICY_CONFIGURATION in result.reasons


def test_score_is_clamped_between_zero_and_one():
    result = engine.evaluate_urgency(**base_kwargs())
    assert 0.0 <= result.score <= 1.0


def test_urgency_bands_come_from_the_pack():
    bands = engine.BandThresholds(0.4, 0.7, 0.9)
    assert urgency_band(0.2, bands) == "low"
    assert urgency_band(0.5, bands) == "moderate"
    assert urgency_band(0.8, bands) == "high"
    assert urgency_band(0.95, bands) == "critical"
    assert urgency_band(0.95, None) is None


# =====================================
# E. RAIN DISCOUNT
# =====================================


def test_rain_discount_is_applied_when_both_conditions_hold():
    result = engine.evaluate_urgency(
        **base_kwargs(rain=RainObservation(61, "forecast:test", 9_900.0))
    )
    assert result.status == STATUS_SCORED
    assert result.rain.adjusted is True
    assert result.rain.probability_met is True
    assert result.rain.moisture_met is True
    assert result.score == pytest.approx(result.rain.score_before * 0.5)
    assert result.rain.score_after == pytest.approx(result.score)


def test_rain_discount_is_not_applied_at_exactly_sixty_percent():
    result = engine.evaluate_urgency(
        **base_kwargs(rain=RainObservation(60, "forecast:test", 9_900.0))
    )
    assert result.rain.probability_met is False
    assert result.rain.adjusted is False
    assert result.score == pytest.approx(result.rain.score_before)


def test_rain_discount_is_not_applied_when_moisture_equals_wilt_plus_margin():
    result = engine.evaluate_urgency(
        **base_kwargs(
            moisture=MoistureObservation(35.0, "%", "valid", True, 9_990.0),
            rain=RainObservation(80, "forecast:test", 9_900.0),
        )
    )
    assert result.rain.moisture_met is False
    assert result.rain.adjusted is False


def test_rain_discount_is_not_applied_when_only_one_condition_holds():
    dry = engine.evaluate_urgency(
        **base_kwargs(rain=RainObservation(80, "forecast:test", 9_900.0))
    )
    assert dry.rain.adjusted is True
    wet = engine.evaluate_urgency(
        **base_kwargs(
            moisture=MoistureObservation(36.0, "%", "valid", True, 9_990.0),
            rain=RainObservation(10, "forecast:test", 9_900.0),
        )
    )
    assert wet.rain.adjusted is False


def test_missing_rain_source_leaves_the_discount_unapplied():
    result = engine.evaluate_urgency(**base_kwargs())
    assert result.rain.adjusted is False
    assert result.rain.as_dict()["available"] is False
    assert result.rain.reason == RAIN_PROBABILITY_UNAVAILABLE
    assert result.score == pytest.approx(result.rain.score_before)


# =====================================
# F. TIME-TO-CRITICAL FALLBACK
# =====================================


def test_declining_trend_gives_a_negative_slope_in_points_per_hour():
    fit = fit_slope(
        [
            MoistureSample(1_000.0, 40.0),
            MoistureSample(1_600.0, 39.8),
            MoistureSample(2_200.0, 39.6),
        ],
        window_end=2_200.0,
    )
    assert fit.available is True
    assert fit.slope_pct_per_hour == pytest.approx(-1.2)
    assert fit.sample_count == 3
    assert fit.observation_start == 1_000.0
    assert fit.observation_end == 2_200.0


def test_stable_trend_gives_zero_slope():
    fit = fit_slope(
        [
            MoistureSample(1_000.0, 40.0),
            MoistureSample(1_600.0, 40.0),
            MoistureSample(2_200.0, 40.0),
        ],
        window_end=2_200.0,
    )
    assert fit.slope_pct_per_hour == pytest.approx(0.0)


def test_increasing_trend_gives_a_positive_slope():
    fit = fit_slope(
        [
            MoistureSample(1_000.0, 38.0),
            MoistureSample(1_600.0, 38.5),
            MoistureSample(2_200.0, 39.0),
        ],
        window_end=2_200.0,
    )
    assert fit.slope_pct_per_hour == pytest.approx(3.0)


def test_noisy_readings_still_produce_a_regression_slope():
    fit = fit_slope(
        [
            MoistureSample(1_000.0, 40.2),
            MoistureSample(1_300.0, 39.1),
            MoistureSample(1_600.0, 39.9),
            MoistureSample(1_900.0, 38.6),
            MoistureSample(2_200.0, 39.0),
        ],
        window_end=2_200.0,
    )
    assert fit.slope_pct_per_hour is not None


def test_insufficient_samples_mark_the_trend_unavailable():
    fit = fit_slope(
        [MoistureSample(1_000.0, 40.0), MoistureSample(2_200.0, 39.5)],
        window_end=2_200.0,
    )
    assert fit.available is False
    assert fit.reason == INSUFFICIENT_TREND_HISTORY


def test_insufficient_span_marks_the_trend_unavailable():
    fit = fit_slope(
        [
            MoistureSample(2_000.0, 40.0),
            MoistureSample(2_030.0, 39.9),
            MoistureSample(2_060.0, 39.8),
        ],
        window_end=2_060.0,
    )
    assert fit.available is False
    assert fit.reason == INSUFFICIENT_TREND_HISTORY


def test_duplicate_timestamps_are_collapsed_to_the_last_value():
    fit = fit_slope(
        [
            MoistureSample(1_000.0, 40.0),
            MoistureSample(1_600.0, 39.8),
            MoistureSample(1_600.0, 39.6),
            MoistureSample(2_200.0, 39.4),
        ],
        window_end=2_200.0,
    )
    assert fit.sample_count == 3
    assert fit.slope_pct_per_hour == pytest.approx(-1.8)


def test_out_of_order_samples_are_sorted():
    fit = fit_slope(
        [
            MoistureSample(2_200.0, 39.6),
            MoistureSample(1_000.0, 40.0),
            MoistureSample(1_600.0, 39.8),
        ],
        window_end=2_200.0,
    )
    assert fit.observation_start == 1_000.0
    assert fit.observation_end == 2_200.0
    assert fit.slope_pct_per_hour == pytest.approx(-1.2)


def test_samples_outside_the_window_are_ignored():
    fit = fit_slope(
        [
            MoistureSample(100.0, 50.0),
            MoistureSample(1_000.0, 40.0),
            MoistureSample(1_600.0, 39.8),
            MoistureSample(2_200.0, 39.6),
        ],
        window_end=2_200.0,
    )
    assert fit.sample_count == 3
    assert fit.observation_start == 1_000.0


def test_non_finite_samples_are_ignored_not_zeroed():
    fit = fit_slope(
        [
            MoistureSample(1_000.0, 40.0),
            MoistureSample(1_600.0, float("nan")),
            MoistureSample(2_200.0, 39.6),
        ],
        window_end=2_200.0,
    )
    assert fit.available is False


def test_already_critical_moisture_needs_no_trend():
    result = engine.evaluate_urgency(
        **base_kwargs(
            moisture=MoistureObservation(20.0, "%", "valid", True, 9_990.0),
            samples=(),
        )
    )
    assert result.status == STATUS_SCORED
    assert result.components["ttc"].value == 1.0
    assert result.trend.ttc_reason == "already_critical"
    assert result.score == pytest.approx(0.4 * 1 + 0.3 * 1 + 0.2 * 0.5 + 0.1 * 0.5)


def test_ttc_beyond_the_horizon_gives_r_zero():
    result = engine.evaluate_urgency(
        **base_kwargs(
            samples=(
                MoistureSample(8_200.0, 40.4),
                MoistureSample(9_100.0, 40.2),
                MoistureSample(10_000.0, 40.0),
            )
        )
    )
    assert result.trend.ttc_hours == pytest.approx(21.875)
    assert result.components["ttc"].value == 0.0


def test_increasing_moisture_cannot_produce_a_score():
    result = engine.evaluate_urgency(
        **base_kwargs(
            samples=(
                MoistureSample(8_200.0, 41.0),
                MoistureSample(9_100.0, 41.5),
                MoistureSample(10_000.0, 42.5),
            )
        )
    )
    assert result.status == STATUS_INSUFFICIENT
    assert result.score is None
    assert TTC_NOT_PROJECTED in result.reasons


def test_trend_reports_its_method_window_and_units():
    result = engine.evaluate_urgency(**base_kwargs())
    trend = result.as_dict()["trend"]
    assert trend["method"] == "linear_30m_fallback"
    assert trend["slope_unit"] == "percentage_points_per_hour"
    assert trend["sample_count"] == 3
    assert trend["observation_start"] == 8_200
    assert trend["observation_end"] == 10_000


# =====================================
# G. ELIGIBILITY AND INSUFFICIENT DATA
# =====================================


def test_valid_calibrated_moisture_is_scored():
    result = engine.evaluate_urgency(**base_kwargs())
    assert result.status == STATUS_SCORED
    assert result.score is not None


def test_uncalibrated_moisture_blocks_the_score():
    result = engine.evaluate_urgency(
        **base_kwargs(
            moisture=MoistureObservation(2400.0, "adc", "uncalibrated", False, 9_990.0)
        )
    )
    assert result.score is None
    assert MOISTURE_UNCALIBRATED in result.reasons


def test_missing_moisture_blocks_the_score():
    result = engine.evaluate_urgency(
        **base_kwargs(moisture=MoistureObservation(None, "%", "missing", False, None))
    )
    assert result.score is None
    assert MOISTURE_MISSING in result.reasons


def test_invalid_moisture_blocks_the_score():
    result = engine.evaluate_urgency(
        **base_kwargs(
            moisture=MoistureObservation(42.5, "%", "out_of_range", True, 9_990.0)
        )
    )
    assert result.score is None
    assert MOISTURE_INVALID in result.reasons


def test_stale_moisture_blocks_the_score():
    result = engine.evaluate_urgency(
        **base_kwargs(
            moisture=MoistureObservation(42.5, "%", "stale", True, 9_000.0)
        )
    )
    assert result.score is None
    assert MOISTURE_STALE in result.reasons


def test_offline_node_blocks_the_score():
    result = engine.evaluate_urgency(**base_kwargs(node_online=False))
    assert result.score is None
    assert NODE_OFFLINE in result.reasons


def test_reserved_farm_has_no_score_and_no_zero():
    result = engine.evaluate_urgency(
        **base_kwargs(
            node_id="farm_c",
            deployment_status="reserved",
            moisture=MoistureObservation(None, "%", "missing", False, None),
        )
    )
    assert result.status == STATUS_RESERVED
    assert result.score is None
    assert result.as_dict()["score"] is None


def test_missing_sensitivity_blocks_the_score():
    data = policy_data()
    data["consumers"][0]["sensitivity"] = None
    policy = load_urgency_policy_data(data, pack="irrigation")
    result = engine.evaluate_urgency(**base_kwargs(policy=policy))
    assert result.score is None
    assert SENSITIVITY_NOT_CONFIGURED in result.reasons


def test_missing_watering_history_blocks_the_score():
    result = engine.evaluate_urgency(**base_kwargs(watering=None))
    assert result.score is None
    assert WATERING_HISTORY_UNAVAILABLE in result.reasons
    assert result.components["gap"].available is True
    assert result.components["ttc"].available is True


def test_future_watering_timestamp_blocks_the_score():
    result = engine.evaluate_urgency(
        **base_kwargs(watering=WateringEvent(10_100.0, "c-1"))
    )
    assert result.score is None
    assert WATERING_TIMESTAMP_INVALID in result.reasons


def test_policy_without_weights_blocks_the_score():
    data = policy_data()
    del data["policy"]["weights"]
    policy = load_urgency_policy_data(data, pack="irrigation")
    assert policy.error is not None
    result = engine.evaluate_urgency(**base_kwargs(policy=policy))
    assert result.score is None
    assert INVALID_POLICY_CONFIGURATION in result.reasons


def test_unavailable_result_still_exposes_available_components():
    result = engine.evaluate_urgency(**base_kwargs(watering=None))
    payload = result.as_dict()
    assert payload["status"] == STATUS_INSUFFICIENT
    assert payload["score"] is None
    assert payload["components"]["gap"]["available"] is True
    assert payload["components"]["wait"]["available"] is False
    assert payload["moisture"]["value"] == 42.5


def test_unknown_consumer_has_no_score():
    result = engine.evaluate_urgency(**base_kwargs(node_id="farm_z"))
    assert result.score is None
    assert INVALID_POLICY_CONFIGURATION in result.reasons


# =====================================
# H. FOUR-FARM WORKED EXAMPLE
# =====================================


@pytest.mark.skip(
    reason=(
        "The blueprint PDF with Section 9.3 and the four-farm input values is "
        "not in the repository. Only the expected outputs (A 0.20, B 0.87, "
        "C 0.15, D 0.81) are documented. The formula is tested independently above."
    )
)
def test_four_farm_worked_example() -> None:
    """Reproduce A 0.20, B 0.87, C 0.15, D 0.81 from the original inputs."""
