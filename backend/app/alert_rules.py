"""Deterministic alert rules.

Pure functions only: they turn observations into alert candidates. The alert
service persists the candidates and the engine decides when a condition clears.

Rules are intentionally conservative. A rule that has no trustworthy source
stays inactive instead of inventing an alert.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

# Alert types.
ALERT_NODE_OFFLINE = "node_offline"
ALERT_STALE_DATA = "stale_data"
ALERT_STUCK_SENSOR = "stuck_sensor"
ALERT_LOW_RESERVOIR = "low_reservoir"
ALERT_SENSOR_FAULT = "sensor_fault"
ALERT_KILL_SWITCH_ACTIVE = "kill_switch_active"
ALERT_SAFETY_RULE_TRIGGERED = "safety_rule_triggered"
# S-14 safety alert types (lower_snake follows the existing convention).
ALERT_SAFETY_RESERVOIR_LOW = "safety_reservoir_low"
ALERT_SAFETY_RUNTIME_CLAMPED = "safety_runtime_clamped"
ALERT_SAFETY_SOAK_INTERVAL = "safety_soak_interval"
ALERT_SAFETY_CONCURRENCY_LIMIT = "safety_concurrency_limit"
ALERT_SAFETY_MOISTURE_SATURATION = "safety_moisture_saturation"
ALERT_SAFETY_DATA_INVALID = "safety_data_invalid"
ALERT_SAFETY_NODE_UNAVAILABLE = "safety_node_unavailable"
ALERT_SAFETY_CONFIGURATION_INVALID = "safety_configuration_invalid"
# S-15 control alert types.
ALERT_DROUGHT_MODE_ACTIVATED = "drought_mode_activated"
ALERT_DROUGHT_MODE_DEACTIVATED = "drought_mode_deactivated"
ALERT_DROUGHT_CONFIGURATION_INCOMPLETE = "drought_configuration_incomplete"
ALERT_KILL_SWITCH_STOP_UNCONFIRMED = "kill_switch_stop_unconfirmed"
SAFETY_ALERT_TYPES: tuple[str, ...] = (
    ALERT_SAFETY_RESERVOIR_LOW,
    ALERT_SAFETY_RUNTIME_CLAMPED,
    ALERT_SAFETY_SOAK_INTERVAL,
    ALERT_SAFETY_CONCURRENCY_LIMIT,
    ALERT_SAFETY_MOISTURE_SATURATION,
    ALERT_SAFETY_DATA_INVALID,
    ALERT_SAFETY_NODE_UNAVAILABLE,
    ALERT_SAFETY_CONFIGURATION_INVALID,
)

ALERT_TYPES: tuple[str, ...] = (
    ALERT_NODE_OFFLINE,
    ALERT_STALE_DATA,
    ALERT_STUCK_SENSOR,
    ALERT_LOW_RESERVOIR,
    ALERT_SENSOR_FAULT,
    ALERT_KILL_SWITCH_ACTIVE,
    ALERT_SAFETY_RULE_TRIGGERED,
    *SAFETY_ALERT_TYPES,
    ALERT_DROUGHT_MODE_ACTIVATED,
    ALERT_DROUGHT_MODE_DEACTIVATED,
    ALERT_DROUGHT_CONFIGURATION_INCOMPLETE,
    ALERT_KILL_SWITCH_STOP_UNCONFIRMED,
)

# Severities and lifecycle statuses (lower case on the wire).
SEVERITY_CRITICAL = "critical"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"
SEVERITIES: tuple[str, ...] = (SEVERITY_CRITICAL, SEVERITY_WARNING, SEVERITY_INFO)

STATUS_ACTIVE = "active"
STATUS_ACKNOWLEDGED = "acknowledged"
STATUS_RESOLVED = "resolved"
STATUSES: tuple[str, ...] = (STATUS_ACTIVE, STATUS_ACKNOWLEDGED, STATUS_RESOLVED)
OPEN_STATUSES: tuple[str, ...] = (STATUS_ACTIVE, STATUS_ACKNOWLEDGED)

#: Shared S-08 freshness threshold, in seconds.
FRESHNESS_THRESHOLD_S = 60.0

#: Default stuck-sensor observation window and minimum number of samples.
STUCK_WINDOW_S = 600.0
STUCK_MIN_SAMPLES = 6

#: Recovery band above the low-reservoir threshold.
LOW_RESERVOIR_HYSTERESIS_PCT = 5.0

#: Measurement qualities that mean the sensor itself is not delivering usable data.
FAULT_QUALITIES: tuple[str, ...] = ("missing", "out_of_range", "sensor_error")

SUGGESTED_ACTIONS: dict[str, str] = {
    ALERT_NODE_OFFLINE: "Check the node power supply and network connectivity.",
    ALERT_STALE_DATA: "Inspect the node connection and the telemetry stream.",
    ALERT_STUCK_SENSOR: "Inspect the affected sensor and its wiring. This is a suspected fault.",
    ALERT_LOW_RESERVOIR: "Inspect the reservoir level and the water supply.",
    ALERT_SENSOR_FAULT: "Inspect the affected sensor, its wiring and the node error list.",
    ALERT_KILL_SWITCH_ACTIVE: (
        "The safety system reports an active or unknown stop state. Do not start any pump."
    ),
    ALERT_SAFETY_RULE_TRIGGERED: "Review the safety rule that fired before any action.",
    ALERT_SAFETY_RESERVOIR_LOW: (
        "Inspect the reservoir level and the water supply. Irrigation is blocked by S1."
    ),
    ALERT_SAFETY_RUNTIME_CLAMPED: (
        "Review the requested runtime. The safety engine reduced it to the allowed maximum."
    ),
    ALERT_SAFETY_SOAK_INTERVAL: (
        "Wait for the minimum soak interval before the next irrigation command."
    ),
    ALERT_SAFETY_CONCURRENCY_LIMIT: (
        "Wait for another pump command to finish. S4 limits concurrent pumps."
    ),
    ALERT_SAFETY_MOISTURE_SATURATION: (
        "Inspect the soil moisture reading. S5 blocks irrigation at or above saturation."
    ),
    ALERT_SAFETY_DATA_INVALID: (
        "Inspect the sensor calibration and quality evidence. S6 blocks invalid data."
    ),
    ALERT_SAFETY_NODE_UNAVAILABLE: (
        "Check node connectivity, reserved status and recent contact evidence."
    ),
    ALERT_SAFETY_CONFIGURATION_INVALID: (
        "Review the active pack safety configuration. ON commands fail closed."
    ),
    ALERT_DROUGHT_MODE_ACTIVATED: (
        "Drought mode is active. Only farms below their critical moisture threshold "
        "may receive irrigation."
    ),
    ALERT_DROUGHT_MODE_DEACTIVATED: (
        "Drought mode was deactivated by an operator. Normal reserve policy applies."
    ),
    ALERT_DROUGHT_CONFIGURATION_INCOMPLETE: (
        "Add a valid resource.drought_reserve_floor_l to the active pack. The reserve "
        "floor was not raised."
    ),
    ALERT_KILL_SWITCH_STOP_UNCONFIRMED: (
        "One or more simulated pump stop requests are unconfirmed. Keep the kill switch "
        "active and inspect the pump state."
    ),
}

#: Rules without a real state source. They never generate an alert.
#: S-14 adds the safety engine and kill-switch safety-state interface, so no
#: safety source is listed as unavailable now.
UNAVAILABLE_RULES: dict[str, str] = {}


@dataclass(frozen=True)
class MetricObservation:
    metric: str
    value: float | None
    raw: float | None
    unit: str
    raw_unit: str | None
    quality: str
    calibrated: bool
    calibration_id: str | None
    age_seconds: float | None


@dataclass(frozen=True)
class NodeObservation:
    node_id: str
    node_type: str
    deployment_status: str
    connection_state: str
    last_telemetry_epoch: int | None
    last_status_epoch: int | None
    metrics: tuple[MetricObservation, ...] = ()

    @property
    def is_active(self) -> bool:
        return self.deployment_status == "active"

    @property
    def is_reserved(self) -> bool:
        return self.deployment_status == "reserved"

    def metric(self, name: str) -> MetricObservation | None:
        return next((item for item in self.metrics if item.metric == name), None)


@dataclass(frozen=True)
class StuckFinding:
    """Evidence that one sensor did not change while peers did."""

    node_id: str
    metric: str
    value: float
    unchanged_for_s: float
    sample_count: int
    peer_node_id: str | None = None
    peer_change: float | None = None

    def as_evidence(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "unchanged_for_s": round(self.unchanged_for_s, 1),
            "sample_count": self.sample_count,
            "peer_node_id": self.peer_node_id,
            "peer_change": self.peer_change,
        }


@dataclass(frozen=True)
class AlertCandidate:
    type: str
    severity: str
    dedupe_key: str
    title: str
    description: str
    suggested_action: str
    source: str
    node_id: str | None = None
    metric: str | None = None
    evidence: Mapping[str, Any] = field(default_factory=dict)
    provenance: str = "measured"


@dataclass(frozen=True)
class RuleConfig:
    freshness_s: float = FRESHNESS_THRESHOLD_S
    low_reservoir_threshold_pct: float | None = None
    low_reservoir_hysteresis_pct: float = LOW_RESERVOIR_HYSTERESIS_PCT
    stuck_window_s: float = STUCK_WINDOW_S
    stuck_min_samples: int = STUCK_MIN_SAMPLES


def metrics_by_metric(node: NodeObservation) -> dict[str, MetricObservation]:
    return {item.metric: item for item in node.metrics}


def _number(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "unknown"
    return f"{value:.{digits}f}"


def _fresh_nodes(
    nodes: Iterable[NodeObservation], now: float, threshold: float
) -> list[NodeObservation]:
    fresh: list[NodeObservation] = []
    for node in nodes:
        if not node.is_active or node.last_telemetry_epoch is None:
            continue
        if now - node.last_telemetry_epoch <= threshold and node.connection_state != "offline":
            fresh.append(node)
    return fresh


def build_candidates(
    nodes: Sequence[NodeObservation],
    *,
    now: float,
    config: RuleConfig,
    stuck_findings: Sequence[StuckFinding] = (),
    keep_low_reservoir_open: bool = False,
) -> list[AlertCandidate]:
    """Return every alert that is currently true. Deterministic ordering."""
    candidates: list[AlertCandidate] = []
    fresh = _fresh_nodes(nodes, now, config.freshness_s)
    fresh_ids = {node.node_id for node in fresh}

    for node in nodes:
        if node.is_reserved:
            continue

        # 1. NODE_OFFLINE: only an explicit offline state from the node.
        if node.connection_state == "offline":
            candidates.append(
                AlertCandidate(
                    type=ALERT_NODE_OFFLINE,
                    severity=SEVERITY_CRITICAL,
                    dedupe_key=f"node_offline:{node.node_id}",
                    node_id=node.node_id,
                    title=f"Node {node.node_id} is offline",
                    description=(
                        f"The node status system reports {node.node_id} as offline. "
                        "No present telemetry is expected while it stays offline."
                    ),
                    suggested_action=SUGGESTED_ACTIONS[ALERT_NODE_OFFLINE],
                    source="rule.node_offline.v1",
                    evidence={
                        "connection_state": node.connection_state,
                        "last_telemetry": node.last_telemetry_epoch,
                        "last_status": node.last_status_epoch,
                    },
                )
            )
            continue

        # 2. STALE_DATA: no recent telemetry from an active node that did report.
        if node.last_telemetry_epoch is not None:
            age = now - node.last_telemetry_epoch
            if age > config.freshness_s:
                others = sorted(fresh_ids - {node.node_id})
                candidates.append(
                    AlertCandidate(
                        type=ALERT_STALE_DATA,
                        severity=SEVERITY_WARNING,
                        dedupe_key=f"stale_data:{node.node_id}",
                        node_id=node.node_id,
                        title=f"No fresh telemetry from {node.node_id}",
                        description=(
                            f"The last telemetry arrived {int(age)} s ago. "
                            f"The freshness limit is {int(config.freshness_s)} s. "
                            + (
                                f"{len(others)} other node(s) still report."
                                if others
                                else "No other node is reporting either."
                            )
                        ),
                        suggested_action=SUGGESTED_ACTIONS[ALERT_STALE_DATA],
                        source="rule.stale_data.v1",
                        evidence={
                            "last_telemetry": node.last_telemetry_epoch,
                            "time_since_last_data_s": int(age),
                            "threshold_s": int(config.freshness_s),
                            "reporting_nodes": others,
                        },
                    )
                )

        # 3. SENSOR_FAULT: the S-08 quality of the latest measurement.
        for metric in node.metrics:
            if metric.quality not in FAULT_QUALITIES:
                continue
            severity = (
                SEVERITY_CRITICAL
                if metric.quality == "sensor_error"
                else SEVERITY_WARNING
            )
            candidates.append(
                AlertCandidate(
                    type=ALERT_SENSOR_FAULT,
                    severity=severity,
                    dedupe_key=f"sensor_fault:{node.node_id}:{metric.metric}",
                    node_id=node.node_id,
                    metric=metric.metric,
                    title=f"Sensor fault on {node.node_id} ({metric.metric})",
                    description=(
                        f"Measurement quality is {metric.quality} for {metric.metric}. "
                        "The reading is not used as a valid value."
                    ),
                    suggested_action=SUGGESTED_ACTIONS[ALERT_SENSOR_FAULT],
                    source="rule.sensor_fault.v1",
                    evidence={
                        "quality": metric.quality,
                        "raw": metric.raw,
                        "raw_unit": metric.raw_unit,
                        "age_seconds": metric.age_seconds,
                    },
                )
            )

    # 4. STUCK_SENSOR: suspected, never confirmed.
    for finding in stuck_findings:
        peer = finding.peer_node_id
        candidates.append(
            AlertCandidate(
                type=ALERT_STUCK_SENSOR,
                severity=SEVERITY_WARNING,
                dedupe_key=f"stuck_sensor:{finding.node_id}:{finding.metric}",
                node_id=finding.node_id,
                metric=finding.metric,
                title=f"Suspected stuck sensor on {finding.node_id} ({finding.metric})",
                description=(
                    f"{finding.metric} stayed at {_number(finding.value)} for "
                    f"{int(finding.unchanged_for_s)} s across {finding.sample_count} samples"
                    + (
                        f" while {peer} changed by {_number(finding.peer_change)}."
                        if peer and finding.peer_change is not None
                        else "."
                    )
                    + " This is a suspicion. The hardware did not report a fault."
                ),
                suggested_action=SUGGESTED_ACTIONS[ALERT_STUCK_SENSOR],
                source="rule.stuck_sensor.v1",
                evidence=finding.as_evidence(),
            )
        )

    # 5. LOW_RESERVOIR: calibrated level only, with a pack threshold.
    threshold = config.low_reservoir_threshold_pct
    if threshold is not None:
        for node in nodes:
            if not node.is_active:
                continue
            level = node.metric("dist_cm")
            if level is None or not level.calibrated or level.unit != "%" or level.value is None:
                continue
            recovery = threshold + config.low_reservoir_hysteresis_pct
            if level.value < threshold or (keep_low_reservoir_open and level.value < recovery):
                candidates.append(
                    AlertCandidate(
                        type=ALERT_LOW_RESERVOIR,
                        severity=SEVERITY_CRITICAL,
                        dedupe_key=f"low_reservoir:{node.node_id}",
                        node_id=node.node_id,
                        metric="dist_cm",
                        title=f"Reservoir level is low ({_number(level.value)} %)",
                        description=(
                            f"The calibrated level is {_number(level.value)} %, below the "
                            f"configured minimum of {_number(threshold)} %. "
                            f"The alert clears at {_number(recovery)} %."
                        ),
                        suggested_action=SUGGESTED_ACTIONS[ALERT_LOW_RESERVOIR],
                        source="rule.low_reservoir.v1",
                        evidence={
                            "level_pct": level.value,
                            "threshold_pct": threshold,
                            "recovery_pct": recovery,
                            "calibration_id": level.calibration_id,
                        },
                    )
                )

    return candidates


def sticky_candidate(alert_type: str, node_id: str | None, metric: str | None) -> str:
    """Dedupe key helper used by tests and callers."""
    if alert_type == ALERT_SENSOR_FAULT:
        return f"sensor_fault:{node_id}:{metric}"
    if alert_type == ALERT_STUCK_SENSOR:
        return f"stuck_sensor:{node_id}:{metric}"
    if alert_type == ALERT_LOW_RESERVOIR:
        return f"low_reservoir:{node_id}"
    return f"{alert_type}:{node_id}"
