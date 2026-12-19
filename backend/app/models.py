"""Persistent SQLAlchemy models for S-04.

Only the tables needed by telemetry ingest, node status and command
acknowledgements are defined here.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    """Naive UTC timestamp. SQLite stores no timezone information."""
    return datetime.now(UTC).replace(tzinfo=None)


class Reading(Base):
    __tablename__ = "readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    metric: Mapped[str] = mapped_column(String(32), nullable=False)
    raw: Mapped[float | None] = mapped_column(Float, nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    quality: Mapped[str] = mapped_column(String(16), nullable=False)

    # S-08 provenance. `raw` is never rewritten. `value` is the best available
    # measurement: the calibrated estimate when one exists, otherwise the raw
    # value in its raw unit.
    raw_unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    calibrated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    calibrated_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    calibrated_unit: Mapped[str | None] = mapped_column(String(16), nullable=True)
    calibration_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    calibration_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quality_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (Index("ix_readings_node_metric_ts", "node_id", "metric", "ts"),)


class Calibration(Base):
    """One immutable calibration revision for one node and sensor.

    Revisions are never updated in place. Activating a revision only moves the
    active flag, so older revisions stay available for audit.
    """

    __tablename__ = "calibrations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    sensor: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    metric: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    method: Mapped[str] = mapped_column(String(32), nullable=False)
    parameters: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("node_id", "sensor", "version", name="uq_calibration_revision"),
        Index("ix_calibrations_node_sensor", "node_id", "sensor"),
    )


class NodeStatusRecord(Base):
    """Latest known connectivity and firmware state for one node.

    `last_uptime_s` is an additive S-04 field used to tell a reboot
    (sequence and uptime both reset) from late out-of-order data.
    """

    __tablename__ = "node_status"

    node_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fw: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rssi: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_uptime_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Last status/LWT message only. Separate from telemetry freshness.
    last_status_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Last accepted telemetry message only. Freshness uses this column.
    last_telemetry_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class NodeStatusEvent(Base):
    """One persisted connectivity transition. Used for chart annotations."""

    __tablename__ = "node_status_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)

    __table_args__ = (
        Index("ix_node_status_events_ts", "ts"),
        Index("ix_node_status_events_node_ts", "node_id", "ts"),
    )


class Alert(Base):
    """One alert episode. History is never deleted.

    An open alert is a row with status active or acknowledged. A resolved row
    stays in the table, so a repeated condition starts a new episode.
    """

    __tablename__ = "alerts"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(600), nullable=False)
    node_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    metric: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dedupe_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    last_observed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    suggested_action: Mapped[str] = mapped_column(String(300), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    provenance: Mapped[str] = mapped_column(String(32), nullable=False, default="measured")

    __table_args__ = (
        Index("ix_alerts_open", "status", "type"),
        Index("ix_alerts_dedupe", "dedupe_key", "status"),
        Index("ix_alerts_node_status", "node_id", "status"),
        Index("ix_alerts_created", "created_at"),
    )


class CommandRecord(Base):
    __tablename__ = "commands"

    cmd_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    actuator: Mapped[str] = mapped_column(String(32), nullable=False)
    command: Mapped[str] = mapped_column(String(16), nullable=False)
    duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cycle_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    updated: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    # S-12 command lifecycle. Additive only: `state` keeps the last MQTT
    # acknowledgement state for existing readers. Local lifecycle is separate.
    allocation_plan_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dispatch_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="simulation")
    lifecycle_status: Mapped[str] = mapped_column(String(24), nullable=False, default="CREATED")
    dispatch_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_dispatch_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_ack_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_ack_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_reason: Mapped[str | None] = mapped_column(String(120), nullable=True)
    completion_deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    payload: Mapped[str | None] = mapped_column(String(500), nullable=True)
    provenance: Mapped[str] = mapped_column(String(16), nullable=False, default="simulation")

    # S-14 safety gate audit link. Additive only.
    safety_evaluation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    safety_outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # S-15 idempotency and trusted manual origin. Additive only.
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    origin_trusted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class OperatingModeState(Base):
    """Singleton row for the persistent S-15 operating mode."""

    __tablename__ = "operating_mode_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    actor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="startup_default")


class OperatingModeTransition(Base):
    __tablename__ = "operating_mode_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    actor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (Index("ix_mode_transitions_changed", "changed_at"),)


class DroughtState(Base):
    """Singleton row for persistent drought state and reserve-floor evidence."""

    __tablename__ = "drought_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    activation_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    activation_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reserve_escalation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="NOT_ACTIVE"
    )
    configuration_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    normal_reserve_floor_l: Mapped[float | None] = mapped_column(Float, nullable=True)
    effective_reserve_floor_l: Mapped[float | None] = mapped_column(Float, nullable=True)
    configured_drought_reserve_floor_l: Mapped[float | None] = mapped_column(Float, nullable=True)
    forecast_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="NOT_IMPLEMENTED"
    )
    operator_suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deactivation_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    deactivation_actor: Mapped[str | None] = mapped_column(String(64), nullable=True)


class DroughtTransition(Base):
    __tablename__ = "drought_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    reserve_escalation_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    effective_reserve_floor_l: Mapped[float | None] = mapped_column(Float, nullable=True)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (Index("ix_drought_transitions_changed", "changed_at"),)


class KillSwitchState(Base):
    """Singleton row for the authoritative software kill switch."""

    __tablename__ = "kill_switch_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    commissioned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    trigger_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activation_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    release_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    release_actor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stop_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    all_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class KillSwitchEvent(Base):
    __tablename__ = "kill_switch_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    actor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="operator")
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    stop_results: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    all_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (Index("ix_kill_switch_events_at", "at"),)


class KillSwitchStopRequest(Base):
    __tablename__ = "kill_switch_stop_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cmd_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False)
    actuator: Mapped[str] = mapped_column(String(32), nullable=False, default="pump")
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    detail: Mapped[str | None] = mapped_column(String(300), nullable=True)
    pump_on_at_check: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("event_id", "request_id", name="uq_kill_switch_stop_request"),
        Index("ix_kill_switch_stop_event", "event_id"),
    )


class SafetyEvaluation(Base):
    """Immutable S-14 safety evaluation record. One row per evaluation.

    Reevaluations create new rows; earlier evidence is never overwritten.
    """

    __tablename__ = "safety_evaluations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    cmd_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    actuator: Mapped[str] = mapped_column(String(32), nullable=False)
    origin: Mapped[str] = mapped_column(String(32), nullable=False)
    command: Mapped[str] = mapped_column(String(16), nullable=False)
    requested_duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    approved_duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    failed_rule_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    warnings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    reason_codes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    rule_results: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    evidence_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    pack_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    configuration_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pack_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    safety_engine_version: Mapped[str] = mapped_column(String(24), nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    provenance: Mapped[str] = mapped_column(String(32), nullable=False)
    dispatch_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    previous_evaluation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        Index("ix_safety_evaluations_node_outcome", "node_id", "outcome"),
        Index("ix_safety_evaluations_evaluated", "evaluated_at"),
    )


class ForecastSnapshot(Base):
    """Immutable forecast prediction captured from a forecasting cycle (S-18).

    A snapshot is one farm/horizon prediction. Original prediction columns are
    never rewritten; matching only attaches actual observation columns later.
    Deterministic IDs and unique constraints stop dashboard refreshes from
    creating duplicate records.
    """

    __tablename__ = "forecast_snapshots"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    farm_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    forecast_created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    target_timestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    horizon_s: Mapped[int] = mapped_column(Integer, nullable=False)
    predicted_moisture: Mapped[float] = mapped_column(Float, nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    training_provenance: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")
    source_reading_timestamp: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    forecast_status: Mapped[str] = mapped_column(String(24), nullable=False)
    quality_status: Mapped[str] = mapped_column(String(24), nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False, default="unknown")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    # Matching evidence is attached later; predicted columns never change.
    actual_moisture: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_timestamp: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    match_status: Mapped[str] = mapped_column(String(24), nullable=False, default="AWAITING_ACTUAL")
    match_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    match_distance_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    matched_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "farm_id",
            "horizon_s",
            "target_timestamp",
            name="uq_forecast_snapshot_target",
        ),
        UniqueConstraint(
            "farm_id",
            "horizon_s",
            "actual_timestamp",
            name="uq_forecast_snapshot_actual",
        ),
        Index("ix_forecast_snapshots_farm_created", "farm_id", "forecast_created_at"),
        Index("ix_forecast_snapshots_match", "match_status", "target_timestamp"),
    )


class DecisionCycleRecord(Base):
    """Immutable audit record for one S-22 agent-graph decision cycle."""

    __tablename__ = "decision_cycles"

    cycle_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    provenance: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    world_timestamp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_ref: Mapped[str | None] = mapped_column(String(96), nullable=True)
    final_decision_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    __table_args__ = (Index("ix_decision_cycles_status_ts", "status", "ts"),)
