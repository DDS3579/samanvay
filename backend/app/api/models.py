"""Pydantic models for the REST API.

These models are the wire format of the HTTP API. They are deliberately
separate from the MQTT contract models in `backend.app.schemas`.
All timestamps are Unix epoch seconds (UTC), matching database storage.
"""

from __future__ import annotations

from typing import Literal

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
    """Latest value of one metric. Raw values stay explicitly uncalibrated."""

    metric: str
    value: float | None = None
    raw: float | None = None
    unit: str
    received_at: int | None = None
    age_seconds: float | None = None
    quality: str
    calibrated: bool = False


class NodeSnapshot(ApiModel):
    node_id: str
    node_type: NodeType
    deployment_status: DeploymentStatus
    connection_state: ConnectionState
    last_seen: int | None = None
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


class ReadingsResponse(RootModel[list[ReadingRecord]]):
    """Chronological list of stored readings (oldest first)."""


class ApiError(ApiModel):
    error: str
    code: str
