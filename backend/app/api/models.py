"""Pydantic models for the REST API.

These models are the wire format of the HTTP API. They are deliberately
separate from the MQTT contract models in `backend.app.schemas`.
All timestamps are Unix epoch seconds (UTC), matching database storage.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel

DeploymentStatus = Literal["active", "reserved"]
ConnectionState = Literal["online", "offline", "unknown"]
NodeType = Literal["farm", "reservoir"]


class ApiModel(BaseModel):
    """Immutable API payload model."""

    model_config = ConfigDict(frozen=True)


# =====================================
# HEALTH
# =====================================


class MqttSnapshot(ApiModel):
    connected: bool
    host: str | None = None
    port: int | None = None
    error: str | None = None


class DatabaseSnapshot(ApiModel):
    connected: bool


class HealthResponse(ApiModel):
    status: Literal["ok", "degraded"]
    project: str
    version: str
    stage: str
    mqtt: MqttSnapshot
    database: DatabaseSnapshot
    active_pack: str
    mode: str
    timestamp: int


# =====================================
# MEASUREMENTS AND NODES
# =====================================


class MeasurementSnapshot(ApiModel):
    """Latest value of one metric with its provenance.

    `value` is the calibrated estimate when `calibrated` is true, otherwise the
    raw value in its raw unit. `raw` is always the original sensor value.
    """

    metric: str
    value: float | None = None
    raw: float | None = None
    unit: str
    received_at: int | None = None
    age_seconds: float | None = None
    quality: str
    calibrated: bool = False
    raw_unit: str | None = None
    calibrated_value: float | None = None
    calibrated_unit: str | None = None
    calibration_id: str | None = None
    calibration_version: int | None = None
    quality_reason: str | None = None


class NodeSnapshot(ApiModel):
    node_id: str
    node_type: NodeType
    deployment_status: DeploymentStatus
    connection_state: ConnectionState
    last_seen: int | None = None
    last_status_seen: int | None = None
    last_telemetry_seen: int | None = None
    seconds_since_last_seen: float | None = None
    uptime_s: int | None = None
    firmware_version: str | None = None
    ip: str | None = None
    rssi: int | None = None
    last_seq: int | None = None
    metric_count: int = 0


class FarmSnapshot(NodeSnapshot):
    metrics: list[MeasurementSnapshot] = Field(default_factory=list)


class ReservoirSnapshot(NodeSnapshot):
    metrics: list[MeasurementSnapshot] = Field(default_factory=list)


class DeploymentSnapshot(ApiModel):
    farm_capacity: int
    active_farm_ids: list[str]
    reserved_farm_ids: list[str]
    reservoir_node_id: str


class FeatureAvailability(ApiModel):
    available: bool = False
    reason: str | None = None


class IntelligenceSnapshot(ApiModel):
    decision: FeatureAvailability = Field(default_factory=FeatureAvailability)
    forecast: FeatureAvailability = Field(default_factory=FeatureAvailability)
    urgency: FeatureAvailability = Field(default_factory=FeatureAvailability)
    alerts: FeatureAvailability = Field(default_factory=FeatureAvailability)


class WorldSnapshot(ApiModel):
    project: str
    version: str
    timestamp: int
    mode: str
    active_pack: str
    deployment: DeploymentSnapshot
    mqtt: MqttSnapshot
    database: DatabaseSnapshot
    farms: list[FarmSnapshot] = Field(default_factory=list)
    reservoir: ReservoirSnapshot | None = None
    intelligence: IntelligenceSnapshot = Field(default_factory=IntelligenceSnapshot)


class NodesResponse(ApiModel):
    count: int
    nodes: list[NodeSnapshot] = Field(default_factory=list)


# =====================================
# READINGS
# =====================================


class ReadingRecord(ApiModel):
    id: int
    ts: int
    node_id: str
    metric: str
    raw: float | None = None
    value: float | None = None
    unit: str
    quality: str
    raw_unit: str | None = None
    calibrated: bool = False
    calibrated_value: float | None = None
    calibrated_unit: str | None = None
    calibration_id: str | None = None
    calibration_version: int | None = None
    quality_reason: str | None = None


class ReadingsResponse(RootModel[list[ReadingRecord]]):
    """Chronological list of stored readings (oldest first)."""


# =====================================
# CALIBRATIONS
# =====================================


class CalibrationCreateRequest(ApiModel):
    """Create one calibration revision.

    Parameters are flat so the error message can name the exact missing field.
    Only the parameters of the requested sensor are used.
    """

    node_id: str
    sensor: str
    dry_reference_raw: int | None = Field(default=None, ge=0, le=4095)
    wet_reference_raw: int | None = Field(default=None, ge=0, le=4095)
    empty_distance_cm: float | None = Field(default=None, ge=20, le=400)
    full_distance_cm: float | None = Field(default=None, ge=20, le=400)
    activate: bool = False


class CalibrationRecordResponse(ApiModel):
    id: str
    node_id: str
    sensor: str
    metric: str
    version: int
    method: str
    parameters: dict[str, float]
    created_at: int
    activated_at: int | None = None
    is_active: bool = False


class CalibrationsResponse(ApiModel):
    count: int
    calibrations: list[CalibrationRecordResponse] = Field(default_factory=list)


class MeasurementQualityRecord(ApiModel):
    node_id: str
    metric: str
    raw: float | None = None
    raw_unit: str | None = None
    value: float | None = None
    unit: str
    quality: str
    quality_reason: str | None = None
    calibrated: bool = False
    calibration_id: str | None = None
    calibration_version: int | None = None
    received_at: int | None = None
    age_seconds: float | None = None
    stale: bool = False


class MeasurementQualityResponse(ApiModel):
    count: int
    freshness_threshold_s: float
    measurements: list[MeasurementQualityRecord] = Field(default_factory=list)


class ApiError(ApiModel):
    error: str
    code: str


# =====================================
# ALERTS
# =====================================


class AlertRecordResponse(ApiModel):
    id: str
    type: str
    severity: str
    status: str
    title: str
    description: str
    node_id: str | None = None
    metric: str | None = None
    dedupe_key: str
    created_at: int
    last_observed_at: int
    acknowledged_at: int | None = None
    acknowledged_by: str | None = None
    resolved_at: int | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    suggested_action: str
    source: str
    provenance: str


class AlertsResponse(ApiModel):
    count: int
    alerts: list[AlertRecordResponse] = Field(default_factory=list)


class AlertCountsResponse(ApiModel):
    active: int = 0
    acknowledged: int = 0
    open: int = 0
    critical: int = 0
    warning: int = 0
    info: int = 0


class AlertAcknowledgeRequest(ApiModel):
    actor: str | None = Field(default=None, max_length=64)


class AlertSourcesResponse(ApiModel):
    available: list[str] = Field(default_factory=list)
    unavailable: dict[str, str] = Field(default_factory=dict)


# =====================================
# NODE HEALTH
# =====================================


class NodeHealthRecord(ApiModel):
    node_id: str
    node_type: str
    deployment_status: str
    connection_state: str
    health: str
    last_contact_at: int | None = None
    last_telemetry_at: int | None = None
    last_status_at: int | None = None
    telemetry_age_seconds: float | None = None
    telemetry_freshness: str
    firmware_version: str | None = None
    ip: str | None = None
    rssi: int | None = None
    uptime_s: int | None = None
    last_seq: int | None = None
    metric_quality: dict[str, int] = Field(default_factory=dict)
    worst_quality: str | None = None
    calibrated_metric_count: int = 0
    open_alert: str | None = None
    reasons: list[str] = Field(default_factory=list)
    provenance: str = "unknown"
    freshness_threshold_s: float


class NodeStatusResponse(ApiModel):
    count: int
    checked_at: int
    freshness_threshold_s: float
    nodes: list[NodeHealthRecord] = Field(default_factory=list)


# =====================================
# HISTORICAL ANALYTICS
# =====================================


class SeriesPoint(ApiModel):
    kind: Literal["sample", "bucket"]
    ts: int
    end_ts: int | None = None
    value: float | None = None
    raw: float | None = None
    quality: str
    samples: int
    min: float | None = None
    max: float | None = None
    avg: float | None = None


class SeriesGap(ApiModel):
    start: int
    end: int


class SeriesGroupResponse(ApiModel):
    unit: str
    raw_unit: str | None = None
    calibrated: bool = False
    calibration_id: str | None = None
    calibration_version: int | None = None
    point_count: int
    sample_count: int
    invalid_count: int
    min: float | None = None
    max: float | None = None
    points: list[SeriesPoint] = Field(default_factory=list)
    gaps: list[SeriesGap] = Field(default_factory=list)


class SeriesResponse(ApiModel):
    node_id: str
    metric: str
    start: int
    end: int
    requested_bucket_seconds: int
    bucket_seconds: int
    limit: int
    gap_threshold_seconds: float
    provenance: str
    sample_count: int
    point_count: int
    invalid_count: int
    first_ts: int | None = None
    last_ts: int | None = None
    series: list[SeriesGroupResponse] = Field(default_factory=list)


class AnalyticsEvent(ApiModel):
    id: str
    ts: int
    kind: str
    severity: str
    title: str
    description: str
    source: str
    node_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class AnalyticsEventsResponse(ApiModel):
    count: int
    start: int
    end: int
    events: list[AnalyticsEvent] = Field(default_factory=list)
