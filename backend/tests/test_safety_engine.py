"""S-14 unit tests: deterministic safety engine rules S1-S8."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from backend.app.engine import safety as engine
from backend.app.safety_service import load_safety_config

NOW = 1_800_000_000.0


def config(**overrides) -> engine.SafetyConfig:
    base = engine.SafetyConfig(
        pack="irrigation",
        pack_version="sha256:testfixture",
        min_level_pct=15.0,
        soak_min=20.0,
        max_concurrent=2,
        saturation_pct=85.0,
        max_command_duration_s=60.0,
        protocol_max_duration_s=60.0,
        actuators={
            "farm_a": engine.ActuatorLimit(
                node_id="farm_a", actuator_id="pump_a", max_on_s=60.0
            ),
            "farm_b": engine.ActuatorLimit(
                node_id="farm_b", actuator_id="pump_b", max_on_s=60.0
            ),
            "farm_c": engine.ActuatorLimit(
                node_id="farm_c", actuator_id="pump_c", max_on_s=60.0
            ),
            "farm_d": engine.ActuatorLimit(
                node_id="farm_d", actuator_id="pump_d", max_on_s=60.0
            ),
        },
    )
    data = base.model_dump()
    data.update(overrides)
    return engine.SafetyConfig.model_validate(data)


def node(node_id: str, *, status: str = "active", online: str = "online", **kw):
    node_type = "reservoir" if node_id == "reservoir" else "farm"
    return engine.NodeSafetyContext(
        node_id=node_id,
        node_type=node_type,
        deployment_status=status,
        connection_state=online,
        last_contact_at=kw.get("last_contact_at", NOW),
        last_telemetry_at=kw.get("last_telemetry_at", NOW),
        last_status_at=kw.get("last_status_at", NOW),
    )


def nodes(**overrides):
    base = {
        "farm_a": node("farm_a"),
        "farm_b": node("farm_b"),
        "farm_c": node("farm_c", status="reserved"),
        "farm_d": node("farm_d", status="reserved"),
        "reservoir": node("reservoir"),
    }
    base.update(overrides)
    return base


def reservoir(**kw) -> engine.MeasurementContext:
    data = dict(
        metric="dist_cm",
        value=50.0,
        raw=42.7,
        raw_unit="cm",
        unit="%",
        calibrated=True,
        quality="valid",
        original_quality="valid",
        received_at=NOW - 5.0,
        age_seconds=5.0,
        calibration_id="res-cal-1",
        calibration_version=1,
        provenance="SIMULATED",
    )
    data.update(kw)
    return engine.MeasurementContext(**data)


def moisture(**kw) -> engine.MeasurementContext:
    data = dict(
        metric="soil_raw",
        value=40.0,
        raw=2310.0,
        unit="%",
        calibrated=True,
        quality="valid",
        original_quality="valid",
        received_at=NOW - 5.0,
        age_seconds=5.0,
        calibration_id="soil-cal-1",
        calibration_version=1,
        provenance="SIMULATED",
    )
    data.update(kw)
    return engine.MeasurementContext(**data)


def context(**overrides) -> engine.SafetyContext:
    base = dict(
        evaluated_at=NOW,
        provenance="SIMULATED",
        nodes=nodes(),
        reservoir=reservoir(),
        moisture=moisture(),
        watering=engine.WateringEvidence(
            history_known=True,
            last_completed_at=NOW - 3600.0,
            command_id="cmd-old",
            evidence_source="completed_actuator_runtime",
        ),
        concurrency=engine.ConcurrencyContext(),
        kill_switch=engine.KillSwitchContext(state="off", source="explicit"),
    )
    base.update(overrides)
    return engine.SafetyContext(**base)


def request(**overrides) -> engine.SafetyCommandRequest:
    base = dict(
        command_id="cmd-1",
        node_id="farm_a",
        actuator="pump",
        command="on",
        requested_duration_s=30.0,
        origin="automatic",
        origin_trusted=False,
    )
    base.update(overrides)
    return engine.SafetyCommandRequest(**base)


def rule(result: engine.SafetyResult, rule_id: str) -> engine.RuleResult:
    return engine.rule_map(result)[rule_id]


# =====================================
# S1 reservoir minimum level
# =====================================


def test_s1_exactly_at_threshold_passes():
    result = engine.evaluate(request(), context(reservoir=reservoir(value=15.0)), config())
    assert rule(result, "S1").status == "PASS"
    assert rule(result, "S1").reason_codes == ["RESERVOIR_LEVEL_SAFE"]
    assert result.outcome == "ALLOW"


def test_s1_above_threshold_passes():
    result = engine.evaluate(request(), context(reservoir=reservoir(value=55.0)), config())
    assert rule(result, "S1").status == "PASS"


def test_s1_below_threshold_blocks():
    result = engine.evaluate(request(), context(reservoir=reservoir(value=14.9)), config())
    assert rule(result, "S1").status == "BLOCK"
    assert "RESERVOIR_BELOW_MINIMUM" in rule(result, "S1").reason_codes
    assert result.outcome == "BLOCK"
    assert result.approved_duration_s is None


def test_s1_missing_calibration_blocks_without_raw_fallback():
    result = engine.evaluate(
        request(),
        context(reservoir=reservoir(calibrated=False, value=None, quality="uncalibrated")),
        config(),
    )
    assert rule(result, "S1").status == "BLOCK"
    assert "RESERVOIR_LEVEL_UNCALIBRATED" in rule(result, "S1").reason_codes


def test_s1_stale_measurement_blocks_automatic():
    result = engine.evaluate(
        request(),
        context(reservoir=reservoir(quality="stale", original_quality="valid", age_seconds=61.0)),
        config(),
    )
    assert rule(result, "S1").status == "BLOCK"
    assert "RESERVOIR_DATA_STALE" in rule(result, "S1").reason_codes


def test_s1_invalid_measurement_blocks():
    result = engine.evaluate(request(), context(reservoir=reservoir(value=150.0)), config())
    assert rule(result, "S1").status == "BLOCK"
    assert "RESERVOIR_LEVEL_UNKNOWN" in rule(result, "S1").reason_codes


def test_s1_out_of_range_quality_blocks():
    result = engine.evaluate(
        request(),
        context(reservoir=reservoir(quality="out_of_range", original_quality="out_of_range")),
        config(),
    )
    assert rule(result, "S1").status == "BLOCK"


def test_s1_missing_reservoir_node_blocks():
    ctx = context(nodes=nodes())
    ctx.nodes.pop("reservoir")
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S1").status == "BLOCK"
    assert "RESERVOIR_LEVEL_UNKNOWN" in rule(result, "S1").reason_codes


def test_s1_unknown_resource_state_blocks():
    result = engine.evaluate(request(), context(reservoir=None), config())
    assert rule(result, "S1").status == "BLOCK"
    assert "RESERVOIR_LEVEL_UNKNOWN" in rule(result, "S1").reason_codes


def test_s1_manual_stale_warning_only_when_last_known_valid_and_safe():
    allowed_ctx = context(
        reservoir=reservoir(quality="stale", original_quality="valid", age_seconds=120.0)
    )
    result = engine.evaluate(request(origin="manual", origin_trusted=True), allowed_ctx, config())
    assert rule(result, "S1").status == "PASS"
    assert result.outcome == "ALLOW"
    assert "MANUAL_STALE_DATA_WARNING" in result.warnings

    unsafe_ctx = context(
        reservoir=reservoir(
            value=10.0, quality="stale", original_quality="valid", age_seconds=120.0
        )
    )
    blocked = engine.evaluate(
        request(origin="manual", origin_trusted=True), unsafe_ctx, config()
    )
    assert rule(blocked, "S1").status == "BLOCK"
    assert "RESERVOIR_BELOW_MINIMUM" in rule(blocked, "S1").reason_codes


# =====================================
# S2 maximum runtime
# =====================================


def test_s2_valid_and_exact_max_duration_pass():
    for duration in (10.0, 30.0, 60.0):
        result = engine.evaluate(request(requested_duration_s=duration), context(), config())
        assert rule(result, "S2").status == "PASS"
        assert result.approved_duration_s == int(duration)
        assert result.outcome == "ALLOW"


def test_s2_above_max_clamps_to_pack_limit():
    result = engine.evaluate(request(requested_duration_s=90.0), context(), config())
    assert rule(result, "S2").status == "CLAMP"
    assert result.outcome == "CLAMP"
    assert result.requested_duration_s == 90.0
    assert result.approved_duration_s == 60
    assert "DURATION_CLAMPED" in result.reason_codes
    assert rule(result, "S2").evidence["effective_max_s"] == 60.0


def test_s2_clamps_to_lower_actuator_limit():
    cfg = config()
    cfg.actuators["farm_a"].max_on_s = 25.0
    result = engine.evaluate(request(requested_duration_s=50.0), context(), cfg)
    assert result.outcome == "CLAMP"
    assert result.approved_duration_s == 25
    assert rule(result, "S2").evidence["actuator_max_s"] == 25.0


def test_s2_clamps_to_protocol_limit_when_lower():
    cfg = config(protocol_max_duration_s=30.0)
    result = engine.evaluate(request(requested_duration_s=45.0), context(), cfg)
    assert result.outcome == "CLAMP"
    assert result.approved_duration_s == 30
    assert rule(result, "S2").evidence["protocol_max_s"] == 30.0


def test_s2_uses_lowest_of_all_limits():
    cfg = config()
    cfg.actuators["farm_a"].max_on_s = 40.0
    cfg.max_command_duration_s = 50.0
    cfg.protocol_max_duration_s = 45.0
    result = engine.evaluate(request(requested_duration_s=55.0), context(), cfg)
    assert result.approved_duration_s == 40


@pytest.mark.parametrize("duration", [0.0, -1.0, -30.0])
def test_s2_zero_and_negative_blocks(duration):
    result = engine.evaluate(request(requested_duration_s=duration), context(), config())
    assert rule(result, "S2").status == "BLOCK"
    assert "DURATION_INVALID" in rule(result, "S2").reason_codes
    assert result.outcome == "BLOCK"


def test_s2_missing_duration_blocks():
    result = engine.evaluate(request(requested_duration_s=None), context(), config())
    assert rule(result, "S2").status == "BLOCK"
    assert "DURATION_MISSING" in rule(result, "S2").reason_codes


@pytest.mark.parametrize("duration", [math.nan, math.inf, -math.inf])
def test_s2_non_finite_duration_blocks(duration):
    result = engine.evaluate(request(requested_duration_s=duration), context(), config())
    assert rule(result, "S2").status == "BLOCK"
    assert "DURATION_INVALID" in rule(result, "S2").reason_codes


def test_s2_invalid_actuator_configuration_blocks():
    cfg = config()
    cfg.actuators["farm_a"].max_on_s = 0.0
    result = engine.evaluate(request(), context(), cfg)
    assert result.outcome == "BLOCK"
    s2 = rule(result, "S2")
    assert s2.status in ("BLOCK", "UNKNOWN")
    assert any(
        code in ("ACTUATOR_CONFIG_INVALID", "SAFETY_CONFIGURATION_INVALID")
        for code in s2.reason_codes
    )


def test_s2_missing_actuator_configuration_blocks():
    cfg = config()
    cfg.actuators.pop("farm_a")
    result = engine.evaluate(request(), context(), cfg)
    assert rule(result, "S2").status == "BLOCK"
    assert "ACTUATOR_CONFIG_INVALID" in rule(result, "S2").reason_codes


def test_s2_never_rounds_up_and_floors_conservatively():
    result = engine.evaluate(request(requested_duration_s=10.9), context(), config())
    assert result.outcome == "ALLOW"
    assert result.approved_duration_s == 10
    assert "DURATION_TRUNCATED_TO_INTEGER" in result.warnings
    tiny = engine.evaluate(request(requested_duration_s=0.5), context(), config())
    assert tiny.outcome == "BLOCK"


def test_s2_off_command_unaffected():
    result = engine.evaluate(request(command="off", requested_duration_s=None), context(), config())
    assert rule(result, "S2").status == "NOT_APPLICABLE"
    assert result.outcome == "ALLOW"
    assert result.approved_duration_s is None


# =====================================
# S3 soak interval
# =====================================


def test_s3_interval_satisfied_passes():
    ctx = context(
        watering=engine.WateringEvidence(
            last_completed_at=NOW - 25 * 60.0,
            command_id="cmd-old",
            evidence_source="completed_actuator_runtime",
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S3").status == "PASS"
    assert "SOAK_INTERVAL_SATISFIED" in rule(result, "S3").reason_codes
    assert rule(result, "S3").evidence["elapsed_min"] == 25.0


def test_s3_exactly_at_interval_passes():
    ctx = context(
        watering=engine.WateringEvidence(
            last_completed_at=NOW - 20 * 60.0,
            evidence_source="completed_actuator_runtime",
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S3").status == "PASS"


def test_s3_just_below_interval_blocks_with_remaining_wait():
    ctx = context(
        watering=engine.WateringEvidence(
            last_completed_at=NOW - (20 * 60.0 - 1.0),
            evidence_source="completed_actuator_runtime",
        )
    )
    result = engine.evaluate(request(), ctx, config())
    s3 = rule(result, "S3")
    assert s3.status == "BLOCK"
    assert "SOAK_INTERVAL_ACTIVE" in s3.reason_codes
    assert s3.evidence["remaining_min"] > 0.0
    assert result.outcome == "BLOCK"


def test_s3_missing_history_blocks_without_commissioning():
    ctx = context(
        watering=engine.WateringEvidence(history_known=True, evidence_source="unavailable")
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S3").status == "BLOCK"
    assert "WATERING_HISTORY_UNKNOWN" in rule(result, "S3").reason_codes


def test_s3_explicit_trustworthy_commissioning_allows_no_prior_watering():
    ctx = context(
        watering=engine.WateringEvidence(
            commissioned_no_prior_watering=True,
            commissioning_reference="commissioning-42",
            evidence_source="commissioning_record",
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S3").status == "PASS"
    assert rule(result, "S3").evidence["no_prior_watering"] is True
    assert "commissioning-42" in str(rule(result, "S3").evidence)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_s3_corrupt_timestamp_blocks(bad):
    ctx = context(
        watering=engine.WateringEvidence(
            last_completed_at=bad, evidence_source="completed_actuator_runtime"
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S3").status == "BLOCK"
    assert "INVALID_WATERING_TIMESTAMP" in rule(result, "S3").reason_codes


def test_s3_future_timestamp_blocks():
    ctx = context(
        watering=engine.WateringEvidence(
            last_completed_at=NOW + 60.0, evidence_source="completed_actuator_runtime"
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S3").status == "BLOCK"
    assert "INVALID_WATERING_TIMESTAMP" in rule(result, "S3").reason_codes


def test_s3_history_query_failure_blocks():
    ctx = context(watering=engine.WateringEvidence(history_known=False))
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S3").status == "BLOCK"


def test_s3_off_command_does_not_need_soak_interval():
    ctx = context(
        watering=engine.WateringEvidence(
            last_completed_at=NOW - 60.0, evidence_source="completed_actuator_runtime"
        )
    )
    result = engine.evaluate(request(command="off", requested_duration_s=None), ctx, config())
    assert rule(result, "S3").status == "NOT_APPLICABLE"
    assert result.outcome == "ALLOW"


# =====================================
# S4 concurrency
# =====================================


def test_s4_zero_active_pumps_pass():
    result = engine.evaluate(request(), context(), config())
    assert rule(result, "S4").status == "PASS"
    assert rule(result, "S4").evidence["projected_count"] == 1


def test_s4_one_active_with_capacity_passes():
    ctx = context(
        concurrency=engine.ConcurrencyContext(
            active_pump_count=1, active_actuator_ids=["farm_b/pump"]
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S4").status == "PASS"
    assert rule(result, "S4").evidence["projected_count"] == 2


def test_s4_at_maximum_concurrency_blocks():
    ctx = context(
        concurrency=engine.ConcurrencyContext(
            active_pump_count=2, active_actuator_ids=["farm_a/pump", "farm_b/pump"]
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S4").status == "BLOCK"
    assert "MAX_CONCURRENT_PUMPS_REACHED" in rule(result, "S4").reason_codes
    assert result.outcome == "BLOCK"


def test_s4_above_max_concurrency_blocks():
    ctx = context(concurrency=engine.ConcurrencyContext(active_pump_count=4))
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S4").status == "BLOCK"
    assert rule(result, "S4").evidence["projected_count"] == 5


def test_s4_reserved_command_slot_counts():
    cfg = config(max_concurrent=2)
    ctx = context(
        concurrency=engine.ConcurrencyContext(
            reserved_pump_count=2, reserved_actuator_ids=["farm_a/pump", "farm_b/pump"]
        )
    )
    result = engine.evaluate(request(), ctx, cfg)
    assert rule(result, "S4").status == "BLOCK"
    one_cfg = config(max_concurrent=1)
    one = context(concurrency=engine.ConcurrencyContext(reserved_pump_count=1))
    assert rule(engine.evaluate(request(), one, one_cfg), "S4").status == "BLOCK"


def test_s4_unknown_pump_state_blocks():
    ctx = context(
        concurrency=engine.ConcurrencyContext(
            pump_state_unknown=True, unknown_actuator_ids=["farm_b/pump"]
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S4").status == "BLOCK"
    assert "PUMP_STATE_UNKNOWN" in rule(result, "S4").reason_codes


def test_s4_negative_counts_block():
    ctx = context(concurrency=engine.ConcurrencyContext(active_pump_count=-1))
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S4").status == "BLOCK"
    assert "PUMP_STATE_UNKNOWN" in rule(result, "S4").reason_codes


def test_s4_off_command_always_permitted_at_concurrency_limit():
    ctx = context(concurrency=engine.ConcurrencyContext(active_pump_count=5))
    result = engine.evaluate(request(command="off", requested_duration_s=None), ctx, config())
    assert rule(result, "S4").status == "NOT_APPLICABLE"
    assert result.outcome == "ALLOW"


# =====================================
# S5 soil saturation
# =====================================


def test_s5_below_saturation_passes():
    result = engine.evaluate(request(), context(moisture=moisture(value=84.9)), config())
    assert rule(result, "S5").status == "PASS"
    assert "MOISTURE_BELOW_SATURATION" in rule(result, "S5").reason_codes


def test_s5_exactly_at_saturation_blocks():
    result = engine.evaluate(request(), context(moisture=moisture(value=85.0)), config())
    assert rule(result, "S5").status == "BLOCK"
    assert "MOISTURE_AT_OR_ABOVE_SATURATION" in rule(result, "S5").reason_codes


def test_s5_above_saturation_blocks():
    result = engine.evaluate(request(), context(moisture=moisture(value=92.0)), config())
    assert rule(result, "S5").status == "BLOCK"


def test_s5_missing_moisture_blocks():
    result = engine.evaluate(request(), context(moisture=None), config())
    assert rule(result, "S5").status == "BLOCK"
    assert "MOISTURE_UNAVAILABLE" in rule(result, "S5").reason_codes


def test_s5_raw_adc_only_and_uncalibrated_blocks():
    raw_only = moisture(
        calibrated=False, value=None, raw=2310.0, quality="uncalibrated",
        original_quality="uncalibrated",
    )
    result = engine.evaluate(request(), context(moisture=raw_only), config())
    assert rule(result, "S5").status == "BLOCK"
    assert "MOISTURE_UNCALIBRATED" in rule(result, "S5").reason_codes

    uncal_quality = moisture(quality="uncalibrated", original_quality="uncalibrated")
    blocked = engine.evaluate(request(), context(moisture=uncal_quality), config())
    assert rule(blocked, "S5").status == "BLOCK"
    assert "MOISTURE_UNCALIBRATED" in rule(blocked, "S5").reason_codes


def test_s5_stale_automatic_blocks_but_manual_narrow_warning_allows():
    stale = context(
        moisture=moisture(
            quality="stale", original_quality="valid", value=40.0, age_seconds=120.0
        ),
        reservoir=reservoir(
            quality="stale", original_quality="valid", value=50.0, age_seconds=120.0
        ),
    )
    automatic = engine.evaluate(request(), stale, config())
    assert rule(automatic, "S5").status == "BLOCK"
    assert automatic.outcome == "BLOCK"

    manual = engine.evaluate(request(origin="manual", origin_trusted=True), stale, config())
    assert rule(manual, "S5").status == "PASS"
    assert manual.outcome == "ALLOW"
    assert "MANUAL_STALE_DATA_WARNING" in manual.warnings


def test_s5_manual_cannot_bypass_saturation_with_stale_last_known():
    ctx = context(
        moisture=moisture(
            quality="stale", original_quality="valid", value=90.0, age_seconds=120.0
        ),
        reservoir=reservoir(
            quality="stale", original_quality="valid", value=50.0, age_seconds=120.0
        ),
    )
    result = engine.evaluate(
        request(origin="manual", origin_trusted=True), ctx, config()
    )
    assert rule(result, "S5").status == "BLOCK"
    assert "MOISTURE_AT_OR_ABOVE_SATURATION" in rule(result, "S5").reason_codes
    assert result.outcome == "BLOCK"


def test_s5_invalid_moisture_value_blocks():
    result = engine.evaluate(request(), context(moisture=moisture(value=150.0)), config())
    assert rule(result, "S5").status == "BLOCK"
    assert "MOISTURE_INVALID" in rule(result, "S5").reason_codes


def test_s5_sensor_error_blocks():
    result = engine.evaluate(
        request(),
        context(moisture=moisture(quality="sensor_error", original_quality="sensor_error")),
        config(),
    )
    assert rule(result, "S5").status == "BLOCK"
    assert "MOISTURE_INVALID" in rule(result, "S5").reason_codes


# =====================================
# S6 data freshness and quality
# =====================================


def test_s6_fresh_valid_automatic_passes():
    result = engine.evaluate(request(), context(), config())
    assert rule(result, "S6").status == "PASS"
    assert "SENSOR_DATA_FRESH" in rule(result, "S6").reason_codes


def test_s6_stale_automatic_blocks():
    ctx = context(
        moisture=moisture(quality="stale", original_quality="valid", age_seconds=61.0)
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S6").status == "BLOCK"
    assert "SENSOR_DATA_STALE" in rule(result, "S6").reason_codes


def test_s6_stale_manual_warning_under_narrow_conditions():
    stale = dict(quality="stale", original_quality="valid", age_seconds=61.0, calibrated=True)
    ctx = context(moisture=moisture(**stale), reservoir=reservoir(**stale))
    result = engine.evaluate(request(origin="manual", origin_trusted=True), ctx, config())
    assert rule(result, "S6").status == "WARN"
    assert "MANUAL_STALE_DATA_WARNING" in rule(result, "S6").reason_codes
    assert result.outcome == "ALLOW"
    assert "MANUAL_STALE_DATA_WARNING" in result.warnings
    assert result.evidence_snapshot["context"]["moisture"]["received_at"] is not None


def test_s6_stale_manual_requires_trusted_origin():
    stale = dict(quality="stale", original_quality="valid", age_seconds=61.0)
    ctx = context(moisture=moisture(**stale), reservoir=reservoir(**stale))
    untrusted = engine.evaluate(
        request(origin="manual", origin_trusted=False), ctx, config()
    )
    assert untrusted.outcome == "BLOCK"
    assert "ORIGIN_UNTRUSTED" in untrusted.reason_codes
    assert rule(untrusted, "S6").status == "BLOCK"


@pytest.mark.parametrize(
    ("measurement", "reason"),
    [
        (
            moisture(quality="missing", original_quality="missing", value=None),
            "MOISTURE_UNAVAILABLE",
        ),
        (
            moisture(
                quality="uncalibrated",
                original_quality="uncalibrated",
                calibrated=False,
                value=None,
            ),
            "MOISTURE_UNCALIBRATED",
        ),
        (moisture(quality="out_of_range", original_quality="out_of_range"), "MOISTURE_INVALID"),
        (moisture(quality="sensor_error", original_quality="sensor_error"), "MOISTURE_INVALID"),
    ],
)
def test_s6_missing_uncalibrated_out_of_range_and_sensor_error_block(measurement, reason):
    result = engine.evaluate(request(), context(moisture=measurement), config())
    assert result.outcome == "BLOCK"
    assert reason in rule(result, "S5").reason_codes
    assert rule(result, "S6").status in ("BLOCK", "UNKNOWN")


def test_s6_unknown_quality_blocks():
    result = engine.evaluate(request(), context(moisture=moisture(quality="weird")), config())
    assert result.outcome == "BLOCK"
    assert rule(result, "S6").status == "BLOCK"
    assert "SENSOR_QUALITY_UNKNOWN" in rule(result, "S6").reason_codes


def test_s6_missing_measurement_blocks():
    result = engine.evaluate(request(), context(moisture=None, reservoir=None), config())
    assert rule(result, "S6").status == "BLOCK"
    assert result.outcome == "BLOCK"


# =====================================
# S7 kill switch
# =====================================


def test_s7_explicit_off_permits_evaluation():
    result = engine.evaluate(
        request(),
        context(kill_switch=engine.KillSwitchContext(state="off", source="trusted")),
        config(),
    )
    assert rule(result, "S7").status == "PASS"
    assert "KILL_SWITCH_OFF" in rule(result, "S7").reason_codes


def test_s7_explicit_on_blocks_every_on_command():
    result = engine.evaluate(
        request(),
        context(kill_switch=engine.KillSwitchContext(state="on", source="trusted")),
        config(),
    )
    assert rule(result, "S7").status == "BLOCK"
    assert "KILL_SWITCH_ACTIVE" in rule(result, "S7").reason_codes
    assert result.outcome == "BLOCK"


@pytest.mark.parametrize("state", ["unknown", "", "missing", "ON?", "off-ish"])
def test_s7_unknown_or_missing_state_blocks_on(state):
    result = engine.evaluate(
        request(),
        context(kill_switch=engine.KillSwitchContext(state=state)),
        config(),
    )
    assert rule(result, "S7").status == "BLOCK"
    assert "KILL_SWITCH_STATE_UNKNOWN" in rule(result, "S7").reason_codes


def test_s7_caller_cannot_spoof_kill_switch_off():
    with pytest.raises(ValidationError):
        engine.SafetyCommandRequest(
            node_id="farm_a", command="on", requested_duration_s=10,
            kill_switch_active=False,  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        engine.SafetyCommandRequest(
            node_id="farm_a", command="on", requested_duration_s=10,
            safety_passed=True,  # type: ignore[call-arg]
        )
    # Caller origin flags do not change the authoritative context state.
    result = engine.evaluate(
        request(origin="automatic", origin_trusted=True),
        context(kill_switch=engine.KillSwitchContext(state="on", source="trusted")),
        config(),
    )
    assert result.outcome == "BLOCK"


def test_s7_off_request_allowed_while_kill_switch_active_and_no_state_is_fabricated():
    result = engine.evaluate(
        request(command="off", requested_duration_s=None),
        context(kill_switch=engine.KillSwitchContext(state="on", source="trusted")),
        config(),
    )
    assert rule(result, "S7").status == "NOT_APPLICABLE"
    assert result.outcome == "ALLOW"
    assert rule(result, "S7").evidence["kill_switch_state"] == "on"


# =====================================
# S8 node connectivity and liveness
# =====================================


def test_s8_active_online_node_with_recent_contact_passes():
    result = engine.evaluate(request(), context(), config())
    s8 = rule(result, "S8")
    assert s8.status == "PASS"
    assert "NODE_ONLINE" in s8.reason_codes
    assert s8.evidence["heartbeat_ack_supported"] is False
    assert s8.evidence["liveness_evidence"] == "online_status_and_recent_contact"


def test_s8_offline_node_blocks_and_lwt_offline_blocks():
    ctx = context(nodes=nodes(farm_a=node("farm_a", online="offline")))
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S8").status == "BLOCK"
    assert "NODE_OFFLINE" in rule(result, "S8").reason_codes


def test_s8_reserved_node_blocks():
    cfg = config()
    ctx = context()
    request_c = request(node_id="farm_c")
    result = engine.evaluate(request_c, ctx, cfg)
    assert rule(result, "S8").status == "BLOCK"
    assert "NODE_RESERVED" in rule(result, "S8").reason_codes


def test_s8_stale_liveness_blocks():
    old = NOW - 61.0
    ctx = context(
        nodes=nodes(
            farm_a=node(
                "farm_a", last_contact_at=old, last_telemetry_at=old, last_status_at=old
            )
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S8").status == "BLOCK"
    assert "NODE_HEARTBEAT_STALE" in rule(result, "S8").reason_codes


def test_s8_missing_liveness_evidence_blocks():
    ctx = context(
        nodes=nodes(
            farm_a=node(
                "farm_a", last_contact_at=None, last_telemetry_at=None, last_status_at=None
            )
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S8").status == "BLOCK"
    assert "NODE_LIVENESS_UNKNOWN" in rule(result, "S8").reason_codes


def test_s8_unknown_node_blocks():
    result = engine.evaluate(request(node_id="farm_z"), context(), config())
    assert rule(result, "S8").status == "BLOCK"
    assert "NODE_NOT_CONFIGURED" in rule(result, "S8").reason_codes


def test_s8_connection_state_unknown_blocks():
    ctx = context(nodes=nodes(farm_a=node("farm_a", online="unknown")))
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S8").status == "BLOCK"
    assert "NODE_LIVENESS_UNKNOWN" in rule(result, "S8").reason_codes


def test_s8_recent_telemetry_contact_alone_is_enough_with_online_status():
    ctx = context(
        nodes=nodes(
            farm_a=node(
                "farm_a", last_contact_at=None, last_telemetry_at=NOW - 2.0,
                last_status_at=None,
            )
        )
    )
    result = engine.evaluate(request(), ctx, config())
    assert rule(result, "S8").status == "PASS"


def test_s8_off_when_node_offline_is_representable_with_unconfirmed_delivery():
    ctx = context(nodes=nodes(farm_a=node("farm_a", online="offline")))
    result = engine.evaluate(request(command="off", requested_duration_s=None), ctx, config())
    assert result.outcome == "ALLOW"
    assert rule(result, "S8").status == "WARN"
    assert "OFF_DELIVERY_UNCONFIRMED" in result.warnings
    assert rule(result, "S8").evidence["delivery_confirmed"] is False
    assert "OFF_IS_STOP_REQUEST_NOT_DELIVERY_CONFIRMATION" in result.warnings


def test_s8_off_when_node_online_is_still_delivery_unconfirmed():
    result = engine.evaluate(
        request(command="off", requested_duration_s=None), context(), config()
    )
    assert result.outcome == "ALLOW"
    assert "OFF_DELIVERY_UNCONFIRMED" in result.warnings
    assert rule(result, "S8").evidence["delivery_confirmed"] is False


# =====================================
# Combined behaviour
# =====================================


def test_combined_all_pass_allow():
    result = engine.evaluate(request(), context(), config())
    assert result.outcome == "ALLOW"
    assert [r.rule_id for r in result.rule_results] == list(engine.RULE_IDS)
    assert all(r.status == "PASS" for r in result.rule_results)
    assert result.failed_rule_ids == []
    assert result.approved_duration_s == 30
    assert result.evaluation_id.startswith("safe-")
    assert result.configuration_version == "sha256:testfixture"
    assert result.safety_engine_version == engine.SAFETY_ENGINE_VERSION
    assert result.provenance == "SIMULATED"


def test_combined_one_rule_blocks():
    result = engine.evaluate(
        request(),
        context(kill_switch=engine.KillSwitchContext(state="on")),
        config(),
    )
    assert result.outcome == "BLOCK"
    assert result.failed_rule_ids == ["S7"]


def test_combined_several_rules_block():
    ctx = context(
        reservoir=reservoir(value=5.0),
        moisture=moisture(value=95.0),
        kill_switch=engine.KillSwitchContext(state="unknown"),
    )
    result = engine.evaluate(request(), ctx, config())
    assert result.outcome == "BLOCK"
    assert {"S1", "S5", "S7"} <= set(result.failed_rule_ids)


def test_combined_clamp_with_other_rules_passing():
    result = engine.evaluate(request(requested_duration_s=120.0), context(), config())
    assert result.outcome == "CLAMP"
    assert result.approved_duration_s == 60
    assert result.failed_rule_ids == []
    assert rule(result, "S2").status == "CLAMP"


def test_combined_block_takes_precedence_over_clamp():
    ctx = context(moisture=moisture(value=90.0))
    result = engine.evaluate(request(requested_duration_s=120.0), ctx, config())
    assert result.outcome == "BLOCK"
    assert result.approved_duration_s is None
    assert rule(result, "S2").status == "CLAMP"
    assert "S5" in result.failed_rule_ids


def test_combined_incomplete_context_blocks():
    ctx = context().model_copy(update={"context_error": "state unavailable"})
    result = engine.evaluate(request(), ctx, config())
    assert result.outcome == "BLOCK"
    assert "SAFETY_CONTEXT_INCOMPLETE" in result.warnings
    assert "SAFETY_CONTEXT_UNAVAILABLE" in result.reason_codes


def test_combined_invalid_config_blocks_and_never_falls_back():
    cfg = config(min_level_pct=150.0)
    result = engine.evaluate(request(), context(), cfg)
    assert result.outcome == "BLOCK"
    assert "SAFETY_CONFIGURATION_INVALID" in result.reason_codes
    missing = engine.evaluate(request(), context(), None)
    assert missing.outcome == "BLOCK"
    assert "SAFETY_CONFIGURATION_INVALID" in missing.reason_codes


def test_combined_off_command_ignores_all_on_rules_even_broken_state():
    ctx = context(
        reservoir=None,
        moisture=None,
        watering=engine.WateringEvidence(history_known=False),
        concurrency=engine.ConcurrencyContext(
            active_pump_count=9, pump_state_unknown=True
        ),
        kill_switch=engine.KillSwitchContext(state="on"),
        nodes=nodes(farm_a=node("farm_a", online="offline")),
    )
    result = engine.evaluate(
        request(command="off", requested_duration_s=None), ctx, None
    )
    assert result.outcome == "ALLOW"
    for rule_id in ("S1", "S2", "S3", "S4", "S5", "S6", "S7"):
        assert rule(result, rule_id).status == "NOT_APPLICABLE"


def test_unknown_origin_agent_unsupported_and_manual_untrusted_rejected():
    for req, reason in [
        (request(origin="llm"), "ORIGIN_UNKNOWN"),
        (request(origin="agent"), "ORIGIN_UNSUPPORTED"),
        (request(origin="manual", origin_trusted=False), "ORIGIN_UNTRUSTED"),
    ]:
        result = engine.evaluate(req, context(), config())
        assert result.outcome == "BLOCK"
        assert reason in result.reason_codes


def test_invalid_actuator_identity_blocks():
    result = engine.evaluate(request(actuator="valve"), context(), config())
    assert result.outcome == "BLOCK"
    assert "ACTUATOR_INVALID" in result.reason_codes


def test_unknown_rule_status_is_never_treated_as_pass():
    result = engine.evaluate(request(), context(), None)
    assert any(r.status == "UNKNOWN" for r in result.rule_results)
    assert result.outcome == "BLOCK"


# =====================================
# Real pack loader configuration
# =====================================


def test_irrigation_pack_loads_exact_thresholds_and_version():
    cfg = load_safety_config("irrigation")
    assert engine.config_errors(cfg) == []
    assert cfg.min_level_pct == 15
    assert cfg.soak_min == 20
    assert cfg.max_concurrent == 2
    assert cfg.saturation_pct == 85
    assert cfg.max_command_duration_s == 60
    assert cfg.protocol_max_duration_s == 60
    assert set(cfg.actuators) == {"farm_a", "farm_b"}
    assert cfg.actuators["farm_a"].actuator_id == "pump_a"
    assert cfg.actuators["farm_a"].max_on_s == 60
    assert cfg.pack_version.startswith("sha256:")


def test_missing_or_invalid_pack_fails_closed(monkeypatch, tmp_path):
    monkeypatch.setattr("backend.app.safety_service.PACK_DIR", tmp_path)
    missing = load_safety_config("irrigation")
    assert engine.config_errors(missing)
    assert missing.config_error is not None

    (tmp_path / "broken.yaml").write_text(
        "resource: {min_level_pct: 150}\n"
        "policy: {safety: {soak_min: -1, max_concurrent: 0, saturation_pct: nope}}\n"
        "actuators: []\n",
        encoding="utf-8",
    )
    broken = load_safety_config("broken")
    errors = engine.config_errors(broken)
    assert errors
    result = engine.evaluate(request(), context(), broken)
    assert result.outcome == "BLOCK"
    assert any(r.status in ("UNKNOWN", "BLOCK") for r in result.rule_results)
