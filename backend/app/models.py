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

    __table_args__ = (
        Index("ix_readings_node_metric_ts", "node_id", "metric", "ts"),
    )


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
    dispatch_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="simulation"
    )
    lifecycle_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="CREATED"
    )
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
