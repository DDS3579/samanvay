"""Deterministic safety engine (S-14, rules S1-S8).

Pure evaluation only: no database, no network, no clock and no random source.
The service layer builds the authoritative context, persists the result and
holds the concurrency lock. This module returns one structured decision for
every proposed command.

Outcomes:
- ALLOW: every required rule passed (warnings do not block).
- CLAMP: a rule reduced the runtime. BLOCK always takes precedence.
- BLOCK: a hard rule failed, evidence is missing or configuration is invalid.

An ALLOW is a software result only. It is not proof of physical installation
safety and it never enables a physical transport.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SAFETY_ENGINE_VERSION = "1.0.0"

#: Contract v1.0 caps ON duration at 60 integer seconds.
PROTOCOL_MAX_DURATION_S = 60.0
FRESHNESS_THRESHOLD_S = 60.0

#: Origins that are active in v1. "agent" is a typed placeholder only.
ACTIVE_ORIGINS: tuple[str, ...] = ("automatic", "manual")
TYPED_ORIGINS: tuple[str, ...] = ("automatic", "manual", "agent")

OUTCOME_ALLOW = "ALLOW"
OUTCOME_CLAMP = "CLAMP"
OUTCOME_BLOCK = "BLOCK"

RULE_PASS = "PASS"
RULE_WARN = "WARN"
RULE_CLAMP = "CLAMP"
RULE_BLOCK = "BLOCK"
RULE_NOT_APPLICABLE = "NOT_APPLICABLE"
RULE_UNKNOWN = "UNKNOWN"

RULE_IDS: tuple[str, ...] = ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8")

RULE_NAMES: dict[str, str] = {
    "S1": "Reservoir minimum level",
    "S2": "Maximum pump runtime",
    "S3": "Minimum soak interval",
    "S4": "Maximum concurrent pumps",
    "S5": "Soil-moisture saturation limit",
    "S6": "Sensor data freshness and quality",
    "S7": "Kill-switch state",
    "S8": "Node connectivity and liveness",
}

VALID_QUALITIES: tuple[str, ...] = (
    "valid",
    "uncalibrated",
    "stale",
    "missing",
    "out_of_range",
    "sensor_error",
)


class SafetyModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SafetyCommandRequest(SafetyModel):
    """A proposed command before the safety gateway.

    There is deliberately no `safety_passed`, `force`, or `kill_switch_active`
    field. Extra fields are forbidden so a caller cannot inject a bypass flag.
    `origin_trusted` is set only by a trusted backend entry point, never by an
    HTTP caller.
    """

    command_id: str | None = None
    node_id: str
    actuator: str = "pump"
    command: Literal["on", "off"]
    requested_duration_s: float | None = None
    origin: str = "automatic"
    origin_trusted: bool = False


class NodeSafetyContext(SafetyModel):
    node_id: str
    node_type: str = "farm"
    configured: bool = True
    deployment_status: str = "unknown"
    connection_state: str = "unknown"
    last_contact_at: float | None = None
    last_status_at: float | None = None
    last_telemetry_at: float | None = None


class MeasurementContext(SafetyModel):
    """One required measurement. `value` is the calibrated value only."""

    metric: str
    value: float | None = None
    raw: float | None = None
    raw_unit: str | None = None
    unit: str | None = None
    calibrated: bool = False
    quality: str = "missing"
    original_quality: str = "missing"
    received_at: float | None = None
    age_seconds: float | None = None
    calibration_id: str | None = None
    calibration_version: int | None = None
    provenance: str = "unknown"


class WateringEvidence(SafetyModel):
    """Last completed watering evidence for one consumer.

    S-13 does not persist per-command pumped volume. When the backend has only
    an actuator completion acknowledgement, `evidence_source` says so
    (`completed_actuator_runtime`) and does not claim metered water delivery.
    """

    history_known: bool = True
    last_completed_at: float | None = None
    command_id: str | None = None
    evidence_source: str = "unavailable"
    evidence_note: str | None = None
    commissioned_no_prior_watering: bool = False
    commissioning_reference: str | None = None


class ConcurrencyContext(SafetyModel):
    active_pump_count: int = 0
    reserved_pump_count: int = 0
    active_actuator_ids: list[str] = Field(default_factory=list)
    reserved_actuator_ids: list[str] = Field(default_factory=list)
    pump_state_unknown: bool = False
    unknown_actuator_ids: list[str] = Field(default_factory=list)


class KillSwitchContext(SafetyModel):
    state: str = "unknown"  # on | off | unknown
    source: str | None = None


class SafetyContext(SafetyModel):
    evaluated_at: float
    provenance: str = "unknown"
    nodes: dict[str, NodeSafetyContext] = Field(default_factory=dict)
    reservoir: MeasurementContext | None = None
    moisture: MeasurementContext | None = None
    watering: WateringEvidence = Field(default_factory=WateringEvidence)
    concurrency: ConcurrencyContext = Field(default_factory=ConcurrencyContext)
    kill_switch: KillSwitchContext = Field(default_factory=KillSwitchContext)
    context_error: str | None = None
    freshness_threshold_s: float = FRESHNESS_THRESHOLD_S


class ActuatorLimit(SafetyModel):
    node_id: str
    actuator_id: str
    max_on_s: float


class SafetyConfig(SafetyModel):
    pack: str
    pack_version: str = "unknown"
    source: str | None = None
    min_level_pct: float = 15.0
    soak_min: float = 20.0
    max_concurrent: int = 2
    saturation_pct: float = 85.0
    max_command_duration_s: float = 60.0
    protocol_max_duration_s: float = PROTOCOL_MAX_DURATION_S
    actuators: dict[str, ActuatorLimit] = Field(default_factory=dict)
    config_error: str | None = None


class RuleResult(SafetyModel):
    rule_id: str
    rule_name: str
    status: str
    reason_codes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class SafetyResult(SafetyModel):
    evaluation_id: str
    command_id: str | None = None
    command_origin: str
    node_id: str
    actuator: str
    command: str
    requested_duration_s: float | None = None
    approved_duration_s: int | None = None
    outcome: str
    rule_results: list[RuleResult] = Field(default_factory=list)
    failed_rule_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    evidence_snapshot: dict[str, Any] = Field(default_factory=dict)
    pack_id: str | None = None
    configuration_version: str | None = None
    pack_version: str | None = None
    safety_engine_version: str = SAFETY_ENGINE_VERSION
    evaluated_at: float
    provenance: str = "unknown"
    simulation_only: bool = True


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def _finite(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _result(
    rule_id: str,
    status: str,
    *,
    reasons: list[str] | None = None,
    warnings: list[str] | None = None,
    evidence: Mapping[str, Any] | None = None,
) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        rule_name=RULE_NAMES[rule_id],
        status=status,
        reason_codes=list(reasons or []),
        warnings=list(warnings or []),
        evidence=dict(evidence or {}),
    )


def config_errors(config: SafetyConfig | None) -> list[str]:
    """Return every invalid safety configuration field. Never raises."""
    if config is None:
        return ["SAFETY_CONFIGURATION_INVALID: no safety configuration"]
    errors: list[str] = []
    if not config.pack or not config.pack.strip():
        errors.append("SAFETY_CONFIGURATION_INVALID: active pack id is missing")
    if config.config_error:
        errors.append(f"SAFETY_CONFIGURATION_INVALID: {config.config_error}")
    min_level = _finite(config.min_level_pct)
    if min_level is None or not 0.0 <= min_level <= 100.0:
        errors.append("SAFETY_CONFIGURATION_INVALID: resource.min_level_pct must be 0-100")
    soak = _finite(config.soak_min)
    if soak is None or soak < 0.0:
        errors.append("SAFETY_CONFIGURATION_INVALID: policy.safety.soak_min must be >= 0")
    if isinstance(config.max_concurrent, bool) or not isinstance(config.max_concurrent, int):
        errors.append(
            "SAFETY_CONFIGURATION_INVALID: policy.safety.max_concurrent must be an integer"
        )
    elif config.max_concurrent < 1:
        errors.append(
            "SAFETY_CONFIGURATION_INVALID: policy.safety.max_concurrent must be positive"
        )
    saturation = _finite(config.saturation_pct)
    if saturation is None or not 0.0 <= saturation <= 100.0:
        errors.append("SAFETY_CONFIGURATION_INVALID: policy.safety.saturation_pct must be 0-100")
    protocol_max = _finite(config.protocol_max_duration_s)
    if protocol_max is None or protocol_max <= 0.0:
        errors.append("SAFETY_CONFIGURATION_INVALID: protocol maximum duration is invalid")
    max_cmd = _finite(config.max_command_duration_s)
    if max_cmd is None or max_cmd <= 0.0:
        errors.append(
            "SAFETY_CONFIGURATION_INVALID: policy.safety.max_command_duration_s must be positive"
        )
    # A stricter protocol or pack limit is valid; S2 always uses the lowest.
    for node_id, actuator in config.actuators.items():
        limit = _finite(actuator.max_on_s)
        if limit is None or limit <= 0.0:
            errors.append(
                f"SAFETY_CONFIGURATION_INVALID: actuator max_on_s for {node_id} must be positive"
            )
        if actuator.node_id != node_id:
            errors.append(
                f"SAFETY_CONFIGURATION_INVALID: actuator node mismatch for {node_id}"
            )
    return errors


def _origin_check(request: SafetyCommandRequest) -> tuple[bool, list[str]]:
    origin = (request.origin or "").strip().lower()
    reasons: list[str] = []
    if origin not in TYPED_ORIGINS:
        return False, ["ORIGIN_UNKNOWN"]
    if origin not in ACTIVE_ORIGINS:
        return False, ["ORIGIN_UNSUPPORTED"]
    if origin == "manual" and not request.origin_trusted:
        return False, ["ORIGIN_UNTRUSTED"]
    return True, reasons


def _stale(measurement: MeasurementContext | None, now: float, threshold: float) -> bool:
    if measurement is None:
        return True
    if measurement.quality == "stale":
        return True
    age = measurement.age_seconds
    if age is None and measurement.received_at is not None:
        age = now - measurement.received_at
    if age is None:
        return True
    return age > threshold


def _bounds_ok(measurement: MeasurementContext | None) -> bool:
    if measurement is None or measurement.value is None:
        return False
    value = _finite(measurement.value)
    return value is not None and 0.0 <= value <= 100.0


def _manual_stale_allowed(
    request: SafetyCommandRequest, measurement: MeasurementContext | None
) -> bool:
    if (request.origin or "").strip().lower() != "manual" or not request.origin_trusted:
        return False
    if measurement is None:
        return False
    if not measurement.calibrated or measurement.value is None:
        return False
    if measurement.original_quality != "valid":
        return False
    if measurement.quality not in ("stale", "valid"):
        return False
    return _bounds_ok(measurement)


# ----------------------------------------------------------------------
# Rules S1-S8
# ----------------------------------------------------------------------

def _s1(request: SafetyCommandRequest, context: SafetyContext, config: SafetyConfig | None,
        errors: list[str]) -> RuleResult:
    if request.command == "off":
        return _result(
            "S1", RULE_NOT_APPLICABLE, reasons=["OFF_COMMAND_PERMITTED"],
            evidence={"off_exception": True},
        )
    if errors:
        return _result(
            "S1", RULE_UNKNOWN, reasons=["SAFETY_CONFIGURATION_INVALID"],
            evidence={"config_errors": errors},
        )
    assert config is not None
    reservoir_nodes = [
        node for node in context.nodes.values()
        if node.node_type == "reservoir" and node.configured
        and node.deployment_status == "active"
    ]
    if not reservoir_nodes or context.reservoir is None:
        return _result(
            "S1", RULE_BLOCK, reasons=["RESERVOIR_LEVEL_UNKNOWN"],
            evidence={"reservoir_node_present": bool(reservoir_nodes)},
        )
    m = context.reservoir
    evidence = {
        "metric": m.metric,
        "value": m.value,
        "unit": "%",
        "quality": m.quality,
        "calibrated": m.calibrated,
        "received_at": m.received_at,
        "age_seconds": m.age_seconds,
        "calibration_id": m.calibration_id,
        "calibration_version": m.calibration_version,
        "threshold_pct": config.min_level_pct,
        "provenance": m.provenance,
    }
    if not m.calibrated or m.value is None:
        reasons = (
            ["RESERVOIR_LEVEL_UNCALIBRATED"]
            if not m.calibrated
            else ["RESERVOIR_LEVEL_UNKNOWN"]
        )
        return _result("S1", RULE_BLOCK, reasons=reasons, evidence=evidence)
    value = _finite(m.value)
    if value is None or not 0.0 <= value <= 100.0:
        evidence["reason"] = "out_of_range"
        return _result("S1", RULE_BLOCK, reasons=["RESERVOIR_LEVEL_UNKNOWN"], evidence=evidence)
    if m.quality in ("missing", "out_of_range", "sensor_error"):
        return _result("S1", RULE_BLOCK, reasons=["RESERVOIR_LEVEL_UNKNOWN"], evidence=evidence)
    if m.quality not in ("valid", "stale"):
        return _result("S1", RULE_BLOCK, reasons=["RESERVOIR_LEVEL_UNKNOWN"], evidence=evidence)
    stale = _stale(m, context.evaluated_at, context.freshness_threshold_s)
    if stale:
        if not _manual_stale_allowed(request, m):
            return _result(
                "S1", RULE_BLOCK, reasons=["RESERVOIR_DATA_STALE"],
                evidence={**evidence, "stale": True},
            )
        evidence["stale"] = True
        evidence["manual_stale_warning"] = True
    if value < config.min_level_pct:
        return _result(
            "S1", RULE_BLOCK, reasons=["RESERVOIR_BELOW_MINIMUM"],
            evidence={**evidence, "below_minimum": True},
        )
    return _result(
        "S1", RULE_PASS, reasons=["RESERVOIR_LEVEL_SAFE"], evidence=evidence
    )


def _s2(request: SafetyCommandRequest, config: SafetyConfig | None,
        errors: list[str]) -> tuple[RuleResult, int | None]:
    if request.command == "off":
        return (
            _result(
                "S2", RULE_NOT_APPLICABLE, reasons=["OFF_COMMAND_PERMITTED"],
                evidence={"off_exception": True, "approved_duration_s": None},
            ),
            None,
        )
    if errors:
        return (
            _result(
                "S2", RULE_UNKNOWN, reasons=["SAFETY_CONFIGURATION_INVALID"],
                evidence={"config_errors": errors},
            ),
            None,
        )
    assert config is not None
    duration = request.requested_duration_s
    if duration is None:
        return (
            _result(
                "S2", RULE_BLOCK, reasons=["DURATION_MISSING"],
                evidence={"requested_duration_s": None},
            ),
            None,
        )
    requested = _finite(duration)
    if requested is None or requested <= 0.0:
        return (
            _result(
                "S2", RULE_BLOCK, reasons=["DURATION_INVALID"],
                evidence={"requested_duration_s": duration},
            ),
            None,
        )
    actuator = config.actuators.get(request.node_id)
    actuator_max = _finite(actuator.max_on_s) if actuator is not None else None
    if actuator is None or actuator_max is None or actuator_max <= 0.0:
        return (
            _result(
                "S2", RULE_BLOCK, reasons=["ACTUATOR_CONFIG_INVALID"],
                evidence={
                    "node_id": request.node_id,
                    "actuator_id": request.actuator,
                    "actuator_configured": actuator is not None,
                },
            ),
            None,
        )
    protocol_max = float(config.protocol_max_duration_s)
    pack_max = float(config.max_command_duration_s)
    effective_limit = min(protocol_max, pack_max, actuator_max)
    max_int = int(math.floor(effective_limit + 1e-9))
    if max_int < 1:
        return (
            _result(
                "S2", RULE_BLOCK, reasons=["ACTUATOR_CONFIG_INVALID"],
                evidence={"effective_limit_s": effective_limit},
            ),
            None,
        )
    evidence = {
        "requested_duration_s": requested,
        "actuator_max_s": actuator_max,
        "pack_max_s": pack_max,
        "protocol_max_s": protocol_max,
        "effective_max_s": effective_limit,
        "effective_max_integer_s": max_int,
        "actuator_id": actuator.actuator_id,
        "provenance": "SIMULATED",
    }
    exceeds = requested > effective_limit + 1e-9 or math.floor(requested + 1e-9) > max_int
    if exceeds:
        evidence["approved_duration_s"] = max_int
        evidence["clamped_from_s"] = requested
        return (
            _result(
                "S2", RULE_CLAMP, reasons=["DURATION_CLAMPED"],
                warnings=["RUNTIME_CLAMPED"], evidence=evidence,
            ),
            max_int,
        )
    # Contract duration is integer seconds. Never round upward.
    approved = int(math.floor(requested + 1e-9))
    if approved < 1:
        return (
            _result(
                "S2", RULE_BLOCK, reasons=["DURATION_INVALID"],
                evidence={**evidence, "requested_duration_s": requested},
            ),
            None,
        )
    evidence["approved_duration_s"] = approved
    warnings: list[str] = []
    if abs(requested - approved) > 1e-9:
        warnings.append("DURATION_TRUNCATED_TO_INTEGER")
    return (
        _result(
            "S2", RULE_PASS, reasons=["DURATION_WITHIN_MAXIMUM"],
            warnings=warnings, evidence=evidence,
        ),
        approved,
    )


def _s3(request: SafetyCommandRequest, context: SafetyContext, config: SafetyConfig | None,
        errors: list[str]) -> RuleResult:
    if request.command == "off":
        return _result(
            "S3", RULE_NOT_APPLICABLE, reasons=["OFF_COMMAND_PERMITTED"],
            evidence={"off_exception": True},
        )
    if errors:
        return _result(
            "S3", RULE_UNKNOWN, reasons=["SAFETY_CONFIGURATION_INVALID"],
            evidence={"config_errors": errors},
        )
    assert config is not None
    watering = context.watering
    base_evidence = {
        "required_interval_min": config.soak_min,
        "history_known": watering.history_known,
        "evidence_source": watering.evidence_source,
        "evidence_note": watering.evidence_note,
        "command_id": watering.command_id,
        "commissioned_no_prior_watering": watering.commissioned_no_prior_watering,
        "commissioning_reference": watering.commissioning_reference,
    }
    if not watering.history_known:
        return _result(
            "S3", RULE_BLOCK, reasons=["WATERING_HISTORY_UNKNOWN"],
            evidence=base_evidence,
        )
    if watering.last_completed_at is None:
        if watering.commissioned_no_prior_watering:
            return _result(
                "S3", RULE_PASS, reasons=["SOAK_INTERVAL_SATISFIED"],
                evidence={
                    **base_evidence,
                    "no_prior_watering": True,
                    "elapsed_min": None,
                    "remaining_min": 0.0,
                },
            )
        return _result(
            "S3", RULE_BLOCK, reasons=["WATERING_HISTORY_UNKNOWN"],
            evidence={**base_evidence, "last_completed_at": None},
        )
    timestamp = _finite(watering.last_completed_at)
    now = _finite(context.evaluated_at) or 0.0
    if timestamp is None or timestamp > now + 1e-6:
        return _result(
            "S3", RULE_BLOCK, reasons=["INVALID_WATERING_TIMESTAMP"],
            evidence={
                **base_evidence,
                "last_completed_at": watering.last_completed_at,
                "evaluated_at": context.evaluated_at,
            },
        )
    elapsed_min = max(0.0, (now - timestamp) / 60.0)
    remaining = max(0.0, float(config.soak_min) - elapsed_min)
    evidence = {
        **base_evidence,
        "last_completed_at": timestamp,
        "elapsed_min": round(elapsed_min, 4),
        "remaining_min": round(remaining, 4),
    }
    if elapsed_min + 1e-9 >= float(config.soak_min):
        return _result(
            "S3", RULE_PASS, reasons=["SOAK_INTERVAL_SATISFIED"], evidence=evidence
        )
    return _result(
        "S3", RULE_BLOCK, reasons=["SOAK_INTERVAL_ACTIVE"], evidence=evidence
    )


def _s4(request: SafetyCommandRequest, context: SafetyContext, config: SafetyConfig | None,
        errors: list[str]) -> RuleResult:
    if request.command == "off":
        return _result(
            "S4", RULE_NOT_APPLICABLE, reasons=["OFF_COMMAND_PERMITTED"],
            evidence={"off_exception": True},
        )
    if errors:
        return _result(
            "S4", RULE_UNKNOWN, reasons=["SAFETY_CONFIGURATION_INVALID"],
            evidence={"config_errors": errors},
        )
    assert config is not None
    c = context.concurrency
    base_evidence = {
        "active_pump_count": c.active_pump_count,
        "reserved_pump_count": c.reserved_pump_count,
        "max_concurrent": config.max_concurrent,
        "active_actuator_ids": list(c.active_actuator_ids),
        "reserved_actuator_ids": list(c.reserved_actuator_ids),
        "pump_state_unknown": c.pump_state_unknown,
        "unknown_actuator_ids": list(c.unknown_actuator_ids),
    }
    if (
        c.pump_state_unknown
        or isinstance(c.active_pump_count, bool)
        or isinstance(c.reserved_pump_count, bool)
        or c.active_pump_count < 0
        or c.reserved_pump_count < 0
    ):
        return _result(
            "S4", RULE_BLOCK, reasons=["PUMP_STATE_UNKNOWN"], evidence=base_evidence
        )
    projected = c.active_pump_count + c.reserved_pump_count + 1
    evidence = {**base_evidence, "projected_count": projected}
    if projected > config.max_concurrent:
        return _result(
            "S4", RULE_BLOCK, reasons=["MAX_CONCURRENT_PUMPS_REACHED"], evidence=evidence
        )
    return _result(
        "S4", RULE_PASS, reasons=["CONCURRENCY_WITHIN_LIMIT"], evidence=evidence
    )


def _s5(request: SafetyCommandRequest, context: SafetyContext, config: SafetyConfig | None,
        errors: list[str]) -> RuleResult:
    if request.command == "off":
        return _result(
            "S5", RULE_NOT_APPLICABLE, reasons=["OFF_COMMAND_PERMITTED"],
            evidence={"off_exception": True},
        )
    if errors:
        return _result(
            "S5", RULE_UNKNOWN, reasons=["SAFETY_CONFIGURATION_INVALID"],
            evidence={"config_errors": errors},
        )
    assert config is not None
    m = context.moisture
    evidence = {
        "metric": "soil_raw",
        "threshold_pct": config.saturation_pct,
        "provenance": m.provenance if m else "unknown",
    }
    if m is None or (m.value is None and m.quality == "missing"):
        return _result(
            "S5", RULE_BLOCK, reasons=["MOISTURE_UNAVAILABLE"], evidence=evidence
        )
    evidence.update(
        {
            "value": m.value,
            "unit": "%",
            "quality": m.quality,
            "original_quality": m.original_quality,
            "calibrated": m.calibrated,
            "received_at": m.received_at,
            "age_seconds": m.age_seconds,
            "calibration_id": m.calibration_id,
            "calibration_version": m.calibration_version,
            "provenance": m.provenance,
        }
    )
    if m.quality == "uncalibrated" or not m.calibrated or m.value is None:
        return _result(
            "S5", RULE_BLOCK, reasons=["MOISTURE_UNCALIBRATED"], evidence=evidence
        )
    value = _finite(m.value)
    if value is None or not 0.0 <= value <= 100.0:
        return _result(
            "S5", RULE_BLOCK, reasons=["MOISTURE_INVALID"], evidence=evidence
        )
    if m.quality == "missing":
        return _result(
            "S5", RULE_BLOCK, reasons=["MOISTURE_UNAVAILABLE"], evidence=evidence
        )
    if m.quality in ("out_of_range", "sensor_error"):
        return _result(
            "S5", RULE_BLOCK, reasons=["MOISTURE_INVALID"], evidence=evidence
        )
    if m.quality not in ("valid", "stale"):
        return _result(
            "S5", RULE_BLOCK, reasons=["MOISTURE_INVALID"], evidence=evidence
        )
    stale = _stale(m, context.evaluated_at, context.freshness_threshold_s)
    if stale:
        if not _manual_stale_allowed(request, m):
            return _result(
                "S5", RULE_BLOCK, reasons=["MOISTURE_UNAVAILABLE"],
                evidence={**evidence, "stale": True},
            )
        evidence["stale"] = True
        evidence["manual_stale_warning"] = True
    if value >= config.saturation_pct:
        return _result(
            "S5", RULE_BLOCK, reasons=["MOISTURE_AT_OR_ABOVE_SATURATION"], evidence=evidence
        )
    return _result(
        "S5", RULE_PASS, reasons=["MOISTURE_BELOW_SATURATION"], evidence=evidence
    )


def _classify_sensor(
    request: SafetyCommandRequest,
    measurement: MeasurementContext | None,
    now: float,
    threshold: float,
) -> tuple[str, str, dict[str, Any], list[str]]:
    """Return (kind, reason_code, evidence, warnings) for one required metric."""
    if measurement is None:
        return "block", "SENSOR_DATA_INVALID", {"present": False}, []
    evidence = {
        "metric": measurement.metric,
        "present": True,
        "calibrated": measurement.calibrated,
        "value": measurement.value,
        "quality": measurement.quality,
        "original_quality": measurement.original_quality,
        "received_at": measurement.received_at,
        "age_seconds": measurement.age_seconds,
        "calibration_id": measurement.calibration_id,
        "calibration_version": measurement.calibration_version,
        "provenance": measurement.provenance,
    }
    if not measurement.calibrated:
        if measurement.quality == "uncalibrated" or measurement.value is None:
            return "block", "SENSOR_DATA_UNCALIBRATED", evidence, []
    if measurement.quality not in VALID_QUALITIES:
        return "warn", "SENSOR_QUALITY_UNKNOWN", evidence, ["SENSOR_QUALITY_UNKNOWN"]
    if measurement.quality == "uncalibrated":
        return "block", "SENSOR_DATA_UNCALIBRATED", evidence, []
    if measurement.quality in ("missing", "out_of_range", "sensor_error"):
        return "warn", "SENSOR_DATA_INVALID", evidence, []
    value = _finite(measurement.value)
    if measurement.value is not None and (value is None or not 0.0 <= value <= 100.0):
        evidence["reason"] = "out_of_range_value"
        return "warn", "SENSOR_DATA_INVALID", evidence, []
    stale = _stale(measurement, now, threshold)
    if stale:
        if _manual_stale_allowed(request, measurement):
            return (
                "warn",
                "SENSOR_DATA_STALE",
                {**evidence, "stale": True},
                ["MANUAL_STALE_DATA_WARNING"],
            )
        return "warn", "SENSOR_DATA_STALE", {**evidence, "stale": True}, []
    if measurement.value is None:
        return "warn", "SENSOR_DATA_INVALID", evidence, []
    return "ok", "SENSOR_DATA_FRESH", evidence, []


def _s6(request: SafetyCommandRequest, context: SafetyContext, config: SafetyConfig | None,
        errors: list[str]) -> RuleResult:
    if request.command == "off":
        return _result(
            "S6", RULE_NOT_APPLICABLE, reasons=["OFF_COMMAND_PERMITTED"],
            evidence={"off_exception": True},
        )
    if errors:
        return _result(
            "S6", RULE_UNKNOWN, reasons=["SAFETY_CONFIGURATION_INVALID"],
            evidence={"config_errors": errors},
        )
    measurements = {
        "soil_moisture": context.moisture,
        "reservoir_level": context.reservoir,
    }
    results: dict[str, dict[str, Any]] = {}
    invalid: list[str] = []
    uncalibrated: list[str] = []
    unknown_quality: list[str] = []
    stale: list[str] = []
    warnings: list[str] = []
    manual_stale = (request.origin or "").strip().lower() == "manual" and request.origin_trusted
    for name, measurement in measurements.items():
        kind, reason, evidence, extra_warnings = _classify_sensor(
            request, measurement, context.evaluated_at, context.freshness_threshold_s
        )
        results[name] = {"kind": kind, "reason": reason, **evidence}
        warnings.extend(extra_warnings)
        if reason == "SENSOR_DATA_UNCALIBRATED":
            uncalibrated.append(name)
        elif reason == "SENSOR_QUALITY_UNKNOWN":
            unknown_quality.append(name)
        elif reason == "SENSOR_DATA_INVALID":
            invalid.append(name)
        elif reason == "SENSOR_DATA_STALE":
            stale.append(name)
    evidence_out = {
        "measurements": results,
        "invalid": invalid,
        "uncalibrated": uncalibrated,
        "stale": stale,
        "unknown_quality": unknown_quality,
        "origin": request.origin,
        "manual_exception_applied": bool(stale and manual_stale),
    }
    if unknown_quality:
        return _result(
            "S6", RULE_BLOCK, reasons=["SENSOR_QUALITY_UNKNOWN"], evidence=evidence_out
        )
    if invalid:
        return _result(
            "S6", RULE_BLOCK, reasons=["SENSOR_DATA_INVALID"], evidence=evidence_out
        )
    if uncalibrated:
        return _result(
            "S6", RULE_BLOCK, reasons=["SENSOR_DATA_UNCALIBRATED"], evidence=evidence_out
        )
    if stale:
        if manual_stale and "MANUAL_STALE_DATA_WARNING" in warnings:
            return _result(
                "S6", RULE_WARN, reasons=["MANUAL_STALE_DATA_WARNING"],
                warnings=warnings, evidence=evidence_out,
            )
        return _result(
            "S6", RULE_BLOCK, reasons=["SENSOR_DATA_STALE"], evidence=evidence_out
        )
    return _result(
        "S6", RULE_PASS, reasons=["SENSOR_DATA_FRESH"], evidence=evidence_out
    )


def _s7(request: SafetyCommandRequest, context: SafetyContext) -> RuleResult:
    if request.command == "off":
        return _result(
            "S7", RULE_NOT_APPLICABLE, reasons=["OFF_COMMAND_PERMITTED"],
            evidence={"off_exception": True, "kill_switch_state": context.kill_switch.state},
        )
    state = (context.kill_switch.state or "").strip().lower()
    evidence = {
        "kill_switch_state": state or "unknown",
        "source": context.kill_switch.source,
    }
    if state == "off":
        return _result("S7", RULE_PASS, reasons=["KILL_SWITCH_OFF"], evidence=evidence)
    if state == "on":
        return _result("S7", RULE_BLOCK, reasons=["KILL_SWITCH_ACTIVE"], evidence=evidence)
    return _result(
        "S7", RULE_BLOCK, reasons=["KILL_SWITCH_STATE_UNKNOWN"], evidence=evidence
    )


def _s8(request: SafetyCommandRequest, context: SafetyContext) -> RuleResult:
    node = context.nodes.get(request.node_id)
    evidence: dict[str, Any] = {
        "node_id": request.node_id,
        "configured": bool(node and node.configured),
        "deployment_status": node.deployment_status if node else "unknown",
        "connection_state": node.connection_state if node else "unknown",
        "last_contact_at": node.last_contact_at if node else None,
        "last_status_at": node.last_status_at if node else None,
        "last_telemetry_at": node.last_telemetry_at if node else None,
        "freshness_threshold_s": context.freshness_threshold_s,
        "heartbeat_ack_supported": False,
        "liveness_evidence": "online_status_and_recent_contact",
    }
    if request.command == "off":
        if node is None or not node.configured:
            return _result(
                "S8", RULE_BLOCK, reasons=["NODE_NOT_CONFIGURED"], evidence=evidence
            )
        if node.connection_state == "offline":
            evidence["delivery_confirmed"] = False
            return _result(
                "S8", RULE_WARN, reasons=["NODE_OFFLINE"],
                warnings=["OFF_DELIVERY_UNCONFIRMED"], evidence=evidence,
            )
        if node.connection_state != "online":
            evidence["delivery_confirmed"] = False
            return _result(
                "S8", RULE_WARN, reasons=["NODE_LIVENESS_UNKNOWN"],
                warnings=["OFF_DELIVERY_UNCONFIRMED"], evidence=evidence,
            )
        evidence["delivery_confirmed"] = False
        return _result(
            "S8", RULE_PASS, reasons=["NODE_ONLINE"],
            warnings=["OFF_DELIVERY_UNCONFIRMED"], evidence=evidence,
        )
    if node is None or not node.configured:
        return _result(
            "S8", RULE_BLOCK, reasons=["NODE_NOT_CONFIGURED"], evidence=evidence
        )
    if node.deployment_status == "reserved":
        return _result("S8", RULE_BLOCK, reasons=["NODE_RESERVED"], evidence=evidence)
    if node.deployment_status != "active":
        return _result(
            "S8", RULE_BLOCK, reasons=["NODE_NOT_CONFIGURED"], evidence=evidence
        )
    if node.connection_state == "offline":
        return _result("S8", RULE_BLOCK, reasons=["NODE_OFFLINE"], evidence=evidence)
    if node.connection_state != "online":
        return _result(
            "S8", RULE_BLOCK, reasons=["NODE_LIVENESS_UNKNOWN"], evidence=evidence
        )
    now = _finite(context.evaluated_at)
    samples = [
        value
        for value in (node.last_contact_at, node.last_telemetry_at, node.last_status_at)
        if value is not None
    ]
    if now is None or not samples:
        return _result(
            "S8", RULE_BLOCK, reasons=["NODE_LIVENESS_UNKNOWN"], evidence=evidence
        )
    finite_samples = [_finite(value) for value in samples]
    finite_samples = [value for value in finite_samples if value is not None]
    if not finite_samples:
        return _result(
            "S8", RULE_BLOCK, reasons=["NODE_LIVENESS_UNKNOWN"], evidence=evidence
        )
    latest = max(finite_samples)
    if latest > now + 1e-6:
        evidence["liveness_age_s"] = None
        return _result(
            "S8", RULE_BLOCK, reasons=["NODE_LIVENESS_UNKNOWN"],
            evidence={**evidence, "reason": "future_contact_timestamp"},
        )
    age = now - latest
    evidence["liveness_age_s"] = round(age, 3)
    if age > context.freshness_threshold_s:
        return _result(
            "S8", RULE_BLOCK, reasons=["NODE_HEARTBEAT_STALE"], evidence=evidence
        )
    return _result("S8", RULE_PASS, reasons=["NODE_ONLINE"], evidence=evidence)


# ----------------------------------------------------------------------
# Combined evaluation
# ----------------------------------------------------------------------

def _deterministic_id(request: SafetyCommandRequest, context: SafetyContext,
                      config: SafetyConfig | None) -> str:
    payload = {
        "request": request.model_dump(mode="json"),
        "context": context.model_dump(mode="json"),
        "config": config.model_dump(mode="json") if config else None,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    return f"safe-{digest}"


def evaluate(
    request: SafetyCommandRequest,
    context: SafetyContext,
    config: SafetyConfig | None,
    *,
    evaluation_id: str | None = None,
) -> SafetyResult:
    """Evaluate S1-S8 and return one fail-closed structured result."""
    errors = config_errors(config) if request.command == "on" else []
    origin_ok, origin_reasons = _origin_check(request)
    node = context.nodes.get(request.node_id)
    identity_ok = bool(
        node is not None
        and node.configured
        and node.node_type == "farm"
        and request.actuator == "pump"
        and request.command in ("on", "off")
    )

    if request.command == "off":
        # OFF is a stop request. It never depends on thresholds or kill switch.
        s1 = _s1(request, context, config, [])
        s2, approved = _s2(request, config, [])
        s3 = _s3(request, context, config, [])
        s4 = _s4(request, context, config, [])
        s5 = _s5(request, context, config, [])
        s6 = _s6(request, context, config, [])
        s7 = _s7(request, context)
        s8 = _s8(request, context)
        if not origin_ok:
            s8 = _result(
                "S8", RULE_BLOCK, reasons=origin_reasons,
                evidence={**s8.evidence, "identity_valid": identity_ok},
            )
        elif not identity_ok:
            s8 = _result(
                "S8", RULE_BLOCK,
                reasons=[
                    "NODE_NOT_CONFIGURED"
                    if node is None or node.node_type != "farm"
                    else "ACTUATOR_INVALID"
                ],
                evidence={**s8.evidence, "identity_valid": False},
            )
        rules = [s1, s2, s3, s4, s5, s6, s7, s8]
        warnings = ["OFF_IS_STOP_REQUEST_NOT_DELIVERY_CONFIRMATION"]
        for rule in rules:
            warnings.extend(rule.warnings)
        off_blocked = not origin_ok or not identity_ok
        outcome = OUTCOME_BLOCK if off_blocked else OUTCOME_ALLOW
        failed = [
            rule.rule_id for rule in rules
            if rule.status in (RULE_BLOCK, RULE_UNKNOWN)
        ]
        return _assemble(
            request, context, config, rules, outcome,
            None, failed, warnings, evaluation_id,
        )

    # ON command:
    s1 = _s1(request, context, config, errors)
    s2, approved = _s2(request, config, errors)
    s3 = _s3(request, context, config, errors)
    s4 = _s4(request, context, config, errors)
    s5 = _s5(request, context, config, errors)
    s6 = _s6(request, context, config, errors)
    s7 = _s7(request, context)
    s8 = _s8(request, context)
    rules = [s1, s2, s3, s4, s5, s6, s7, s8]

    # Incomplete authoritative context is always a fail-closed block, even if
    # individual rules happened to receive partial data.
    if context.context_error and not any(rule.status == RULE_BLOCK for rule in rules):
        rules[5] = _result(
            "S6", RULE_BLOCK, reasons=["SAFETY_CONTEXT_UNAVAILABLE"],
            evidence={"context_error": context.context_error},
        )

    # Origin and identity failures are hard blocks. Attach them to S8 so every
    # response still has eight explicit rules.
    if not origin_ok:
        s8 = _result(
            "S8", RULE_BLOCK, reasons=[*origin_reasons, *s8.reason_codes]
            if s8.status == RULE_BLOCK
            else origin_reasons,
            evidence={**s8.evidence, "origin": request.origin,
                      "origin_trusted": request.origin_trusted},
        )
        rules[7] = s8
    if not identity_ok:
        reason = (
            "NODE_NOT_CONFIGURED"
            if node is None or node.node_type != "farm"
            else "ACTUATOR_INVALID"
        )
        s8 = _result(
            "S8", RULE_BLOCK, reasons=[reason],
            evidence={**s8.evidence, "identity_valid": False},
        )
        rules[7] = s8

    failed = [
        rule.rule_id for rule in rules
        if rule.status in (RULE_BLOCK, RULE_UNKNOWN)
    ]
    any_block = any(rule.status == RULE_BLOCK for rule in rules)
    any_unknown = any(rule.status == RULE_UNKNOWN for rule in rules)
    any_clamp = any(rule.status == RULE_CLAMP for rule in rules)
    warnings: list[str] = []
    for rule in rules:
        warnings.extend(rule.warnings)
    if errors:
        warnings.append("SAFETY_CONFIGURATION_INVALID")
    if context.context_error:
        warnings.append("SAFETY_CONTEXT_INCOMPLETE")
    if any_block or any_unknown or errors:
        outcome = OUTCOME_BLOCK
        approved = None
    elif any_clamp:
        outcome = OUTCOME_CLAMP
        if approved is None:
            outcome = OUTCOME_BLOCK
            failed.append("S2")
    else:
        outcome = OUTCOME_ALLOW
    return _assemble(
        request, context, config, rules, outcome, approved, failed, warnings,
        evaluation_id,
    )


def _assemble(
    request: SafetyCommandRequest,
    context: SafetyContext,
    config: SafetyConfig | None,
    rules: list[RuleResult],
    outcome: str,
    approved: int | None,
    failed: list[str],
    warnings: list[str],
    evaluation_id: str | None,
) -> SafetyResult:
    reason_codes: list[str] = []
    for rule in rules:
        for code in rule.reason_codes:
            if code not in reason_codes:
                reason_codes.append(code)
    clean_warnings: list[str] = []
    for warning in warnings:
        if warning and warning not in clean_warnings:
            clean_warnings.append(warning)
    snapshot = {
        "request": request.model_dump(mode="json"),
        "context": context.model_dump(mode="json"),
        "config": config.model_dump(mode="json") if config is not None else None,
    }
    return SafetyResult(
        evaluation_id=evaluation_id or _deterministic_id(request, context, config),
        command_id=request.command_id,
        command_origin=request.origin,
        node_id=request.node_id,
        actuator=request.actuator,
        command=request.command,
        requested_duration_s=(
            float(request.requested_duration_s)
            if request.requested_duration_s is not None
            else None
        ),
        approved_duration_s=approved if outcome in (OUTCOME_ALLOW, OUTCOME_CLAMP)
        and request.command == "on" else None,
        outcome=outcome,
        rule_results=rules,
        failed_rule_ids=list(dict.fromkeys(failed)),
        warnings=clean_warnings,
        reason_codes=reason_codes,
        evidence_snapshot=snapshot,
        pack_id=config.pack if config is not None else None,
        configuration_version=config.pack_version if config is not None else None,
        pack_version=config.pack_version if config is not None else None,
        evaluated_at=float(context.evaluated_at),
        provenance=context.provenance,
        simulation_only=str(context.provenance).upper() != "PHYSICAL",
    )


def rule_map(result: SafetyResult) -> dict[str, RuleResult]:
    """Convenience lookup by rule ID."""
    return {rule.rule_id: rule for rule in result.rule_results}
