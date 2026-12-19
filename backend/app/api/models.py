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
# URGENCY (S-10)
# =====================================


class UrgencyComponentResponse(ApiModel):
    value: float | None = None
    weight: float | None = None
    available: bool = False
    reason: str | None = None


class UrgencyPolicyResponse(ApiModel):
    pack: str
    target: float | None = None
    critical: float | None = None
    wilt: float | None = None
    sensitivity: float | None = None
    horizon_h: float
    weights: dict[str, float] | None = None
    bands: dict[str, float] | None = None


class UrgencyMoistureResponse(ApiModel):
    value: float | None = None
    unit: str
    quality: str
    calibrated: bool
    received_at: int | None = None
    calibration_id: str | None = None
    calibration_version: int | None = None


class UrgencyTrendResponse(ApiModel):
    method: str
    window_s: float
    available: bool
    reason: str | None = None
    ttc_reason: str | None = None
    sample_count: int
    observation_start: int | None = None
    observation_end: int | None = None
    slope: float | None = None
    slope_unit: str
    ttc_hours: float | None = None
    source: str | None = None
    model: str | None = None
    forecast_generated_at: int | None = None


class UrgencyWateringResponse(ApiModel):
    available: bool
    completed_at: int
    hours_since: float
    evidence: str
    command_id: str


class UrgencyRainResponse(ApiModel):
    available: bool = False
    applied: bool = False
    reason: str | None = None
    probability_pct: float | None = None
    source: str | None = None
    observed_at: int | None = None
    discount: dict[str, float] | None = None
    probability_condition_met: bool | None = None
    moisture_condition_met: bool | None = None
    score_before: float | None = None
    score_after: float | None = None


class UrgencyNodeResponse(ApiModel):
    node_id: str
    node_type: str
    deployment_status: str
    status: str
    score: float | None = None
    band: str | None = None
    components: dict[str, UrgencyComponentResponse] = Field(default_factory=dict)
    reasons: list[str] = Field(default_factory=list)
    policy: UrgencyPolicyResponse
    moisture: UrgencyMoistureResponse | None = None
    trend: UrgencyTrendResponse | None = None
    watering: UrgencyWateringResponse | None = None
    rain: UrgencyRainResponse
    provenance: str = "unknown"
    generated_at: int


class UrgencyResponse(ApiModel):
    generated_at: int
    active_pack: str
    method: str
    provenance: str
    policy: dict[str, Any] | None = None
    count: int
    scored_count: int
    nodes: list[UrgencyNodeResponse] = Field(default_factory=list)


# =====================================
# ALLOCATION PREVIEW (S-11)
# =====================================


class AllocationResourceResponse(ApiModel):
    volume_l: float | None = None
    available: bool = False
    source: str | None = None
    reason: str | None = None
    execution_status: str


class AllocationBudgetResponse(ApiModel):
    volume_l: float | None = None
    reserve_floor_l: float | None = None
    available_l: float | None = None
    allocated_l: float
    remaining_l: float | None = None
    source: str | None = None
    reason: str | None = None


class AllocationEntryResponse(ApiModel):
    node_id: str
    priority_rank: int | None = None
    eligible: bool
    allocated: bool
    urgency_score: float | None = None
    urgency_status: str
    current_moisture: float | None = None
    target_moisture: float | None = None
    critical_moisture: float | None = None
    pct_per_litre: float | None = None
    requested_litres: float | None = None
    allocated_litres: float
    flow_lps: float | None = None
    max_run_s: float | None = None
    max_delivery_l: float | None = None
    proposed_runtime_s: float | None = None
    limiting_constraint: str | None = None
    reason: str
    detail: str | None = None
    quality: str
    provenance: str
    execution_status: str


class AllocationSummaryResponse(ApiModel):
    eligible_count: int
    ineligible_count: int
    allocated_count: int
    not_allocated_count: int
    total_available_l: float | None = None
    total_allocated_l: float
    unallocated_l: float | None = None


class AllocationPreviewResponse(ApiModel):
    plan_id: str | None = None
    generated_at: int
    status: str
    execution_status: str
    pack: str
    allocator_version: str | None = None
    input_snapshot_at: int
    policy: dict[str, Any] | None = None
    resource: AllocationResourceResponse | None = None
    budget: AllocationBudgetResponse | None = None
    consumers: list[AllocationEntryResponse] = Field(default_factory=list)
    summary: AllocationSummaryResponse | None = None
    constraints: list[str] = Field(default_factory=list)
    rain_deferral_available: bool = False
    error: str | None = None
    provenance: str = "unknown"
    urgency_generated_at: int | None = None
    urgency_method: str | None = None


# =====================================
# COMMANDS (S-12, simulation only)
# =====================================


class CommandRecordResponse(ApiModel):
    cmd_id: str
    node_id: str
    actuator: str
    command: Literal["on", "off"]
    duration_s: int | None = None
    allocation_plan_id: str | None = None
    created_at: int | None = None
    lifecycle_status: str
    last_ack_state: str | None = None
    last_ack_at: int | None = None
    dispatch_mode: str
    dispatch_attempts: int = 0
    retry_count: int = 0
    last_dispatch_at: int | None = None
    started_at: int | None = None
    completed_at: int | None = None
    completion_deadline: int | None = None
    failure_reason: str | None = None
    request_id: str | None = None
    safety_evaluation_id: str | None = None
    safety_outcome: str | None = None
    provenance: str
    execution_status: str = "SIMULATED"
    simulation_only: bool = True


class CommandsResponse(ApiModel):
    count: int
    simulation_only: bool = True
    commands: list[CommandRecordResponse] = Field(default_factory=list)


class ActuationCountsResponse(ApiModel):
    CREATED: int = 0
    SIMULATED_DISPATCHED: int = 0
    RECEIVED: int = 0
    STARTED: int = 0
    DONE: int = 0
    REJECTED: int = 0
    DEVICE_EXPIRED: int = 0
    START_TIMEOUT: int = 0
    COMPLETION_TIMEOUT: int = 0
    CANCELLED: int = 0


class ActuationStatusResponse(ApiModel):
    simulation_only: bool = True
    dispatch_mode: str
    transport: str
    transport_simulated: bool = True
    in_flight: int = 0
    counts: ActuationCountsResponse
    ack_window_s: float
    completion_grace_s: float
    max_retries: int


# =====================================
# SIMULATION CONTROL (S-13)
# =====================================


class SimScenarioSummary(ApiModel):
    id: str
    name: str
    description: str
    provenance: str = "SIMULATED"
    duration_s: float
    seed: int
    default_speed: float
    active_farms: list[str]
    active_nodes: list[str]
    faults: list[dict[str, Any]] = Field(default_factory=list)
    start_epoch_s: float | None = None
    simulation_config_version: str | None = None


class SimScenariosResponse(ApiModel):
    count: int
    provenance: str = "SIMULATED"
    scenarios: list[SimScenarioSummary] = Field(default_factory=list)


class SimStartRequest(ApiModel):
    scenario_id: str = Field(min_length=1, max_length=64)
    seed: int | None = None
    speed: float | None = None


class SimSpeedRequest(ApiModel):
    speed: float


class BenchRunRequest(ApiModel):
    scenarios: list[str] | None = None
    scenario: str | None = None
    policies: list[str] | None = None
    policy: str | None = None
    seeds: list[int] | None = None
    seed: int | None = None
    duration_s: float | None = None
    speed: float | None = None
    rerun: bool = False
    experiment_id: str | None = Field(default=None, min_length=1, max_length=80)


class SimStatusResponse(ApiModel):
    simulation_mode: bool = False
    available: bool = False
    provenance: str = "SIMULATED"
    simulation_only: bool = True
    state: str
    error: str | None = None
    last_error: str | None = None
    run_id: str | None = None
    scenario_id: str | None = None
    seed: int | None = None
    speed: float = 1.0
    paused: bool = False
    virtual_now: float | None = None
    virtual_start: float | None = None
    elapsed_s: float = 0.0
    duration_s: float | None = None
    remaining_s: float | None = None
    active_nodes: list[str] = Field(default_factory=list)
    active_faults: list[dict[str, Any]] = Field(default_factory=list)
    fault_timeline: list[dict[str, Any]] = Field(default_factory=list)
    pumps: dict[str, dict[str, Any]] = Field(default_factory=dict)
    reservoir: dict[str, Any] | None = None
    weather: dict[str, Any] | None = None
    simulation_config_version: str | None = None


# =====================================
# SAFETY ENGINE (S-14, read-only)
# =====================================


class SafetyActuatorLimitResponse(ApiModel):
    node_id: str
    actuator_id: str
    max_on_s: float


class SafetyConfigurationResponse(ApiModel):
    pack: str
    pack_version: str
    source: str | None = None
    min_level_pct: float
    soak_min: float
    max_concurrent: int
    saturation_pct: float
    max_command_duration_s: float
    protocol_max_duration_s: float = 60.0
    actuators: list[SafetyActuatorLimitResponse] = Field(default_factory=list)


class SafetyKillSwitchResponse(ApiModel):
    state: str
    source: str | None = None
    authoritative: bool = False


class SafetyCountsResponse(ApiModel):
    total: int = 0
    allow: int = 0
    clamp: int = 0
    block: int = 0


class SafetyStatusResponse(ApiModel):
    available: bool = True
    safety_engine_version: str
    provenance: str
    pack: str
    pack_version: str
    configuration_valid: bool
    configuration_errors: list[str] = Field(default_factory=list)
    configuration: SafetyConfigurationResponse
    kill_switch: SafetyKillSwitchResponse
    counts: SafetyCountsResponse
    open_safety_alerts: dict[str, int] = Field(default_factory=dict)
    safety_alert_types: list[str] = Field(default_factory=list)
    deferred_to_s15: list[str] = Field(default_factory=list)


class SafetyRuleResultResponse(ApiModel):
    rule_id: str
    rule_name: str
    status: str
    reason_codes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class SafetyEvaluationResponse(ApiModel):
    evaluation_id: str
    command_id: str | None = None
    command_origin: str
    node_id: str
    actuator: str
    command: Literal["on", "off"]
    requested_duration_s: float | None = None
    approved_duration_s: int | None = None
    outcome: Literal["ALLOW", "CLAMP", "BLOCK"]
    rule_results: list[SafetyRuleResultResponse] = Field(default_factory=list)
    failed_rule_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    evidence_snapshot: dict[str, Any] = Field(default_factory=dict)
    pack_id: str | None = None
    configuration_version: str | None = None
    pack_version: str | None = None
    safety_engine_version: str
    evaluated_at: float
    provenance: str
    simulation_only: bool = True
    dispatch_outcome: str | None = None
    previous_evaluation_id: str | None = None


class SafetyEvaluationsResponse(ApiModel):
    count: int
    simulation_only: bool = True
    evaluations: list[SafetyEvaluationResponse] = Field(default_factory=list)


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


# =====================================
# CONTROL PLANE (S-15)
# =====================================


class ControlModeRequest(ApiModel):
    mode: str = Field(min_length=1, max_length=16)
    reason: str | None = Field(default=None, max_length=300)
    actor: str | None = Field(default=None, max_length=64)


class ControlManualRequest(ApiModel):
    node_id: str = Field(min_length=1, max_length=32)
    duration_s: int = Field(ge=1, le=60)
    request_id: str = Field(min_length=1, max_length=128)
    actor: str | None = Field(default=None, max_length=64)
    reason: str | None = Field(default=None, max_length=120)


class ControlConfirmRequest(ApiModel):
    confirm: bool = False
    reason: str | None = Field(default=None, max_length=300)
    actor: str | None = Field(default=None, max_length=64)


class ControlStatusResponse(ApiModel):
    simulation_only: bool = True
    provenance: str
    mode: dict[str, Any]
    drought: dict[str, Any]
    kill_switch: dict[str, Any]
    pumps: list[dict[str, Any]] = Field(default_factory=list)
    already_active: bool = False


class ControlManualResponse(ApiModel):
    accepted: bool
    idempotent: bool = False
    safety_outcome: str | None = None
    lifecycle_status: str | None = None
    blocked_reason: str | None = None
    dispatched: bool = False
    command: CommandRecordResponse
    simulation_only: bool = True


class ControlHistoryResponse(ApiModel):
    simulation_only: bool = True
    mode_transitions: list[dict[str, Any]] = Field(default_factory=list)
    drought_transitions: list[dict[str, Any]] = Field(default_factory=list)
    kill_switch_events: list[dict[str, Any]] = Field(default_factory=list)


# =====================================
# FORECAST PROVENANCE (S-16)
# =====================================


class ForecastOutputResponse(ApiModel):
    value: float | None = None
    model: str = "none"
    status: str = "unavailable"
    clipped: bool = False
    raw_value: float | None = None
    bounds: dict[str, float] = Field(default_factory=dict)
    warning: str | None = None
    reason: str | None = None
    fallback_reason: str | None = None


class ForecastFarmResponse(ApiModel):
    farm_id: str
    configured: bool = True
    deployment_status: str
    status: str
    status_reason: str | None = None
    reasons: list[str] = Field(default_factory=list)
    forecast_timestamp: int
    last_input_timestamp: int | None = None
    current_moisture: float | None = None
    current_calibrated_moisture: float | None = None
    moisture_unit: str = "%"
    critical_threshold: float | None = None
    wilt_threshold: float | None = None
    m_min: float | None = None
    target_moisture: float | None = None
    predicted_moisture_30m: float | None = None
    predicted_moisture_60m: float | None = None
    forecast_30m: dict[str, Any] = Field(default_factory=dict)
    forecast_60m: dict[str, Any] = Field(default_factory=dict)
    ttc_hours: float | None = None
    ttc_status: str = "unavailable"
    ttc_reason: str | None = None
    ttc_model: str | None = None
    ttc_source: dict[str, Any] = Field(default_factory=dict)
    selected_model: dict[str, str] = Field(default_factory=dict)
    model_training_timestamp: int | None = None
    model_version: str | None = None
    validation_metrics: dict[str, Any] = Field(default_factory=dict)
    training_provenance: dict[str, Any] = Field(default_factory=dict)
    data_quality: dict[str, Any] = Field(default_factory=dict)
    prediction_bounds: dict[str, float] = Field(default_factory=dict)
    clipping_warning: bool = False
    warnings: list[str] = Field(default_factory=list)


class ForecastResponse(ApiModel):
    generated_at: int
    active_pack: str
    forecast_version: str
    model_name: str
    weather_available: bool = False
    rain_probability_available: bool = False
    feature_schema: list[str] = Field(default_factory=list)
    rain_feature_schema: list[str] = Field(default_factory=list)
    prediction_bounds: dict[str, float] = Field(default_factory=dict)
    ttc_step_s: float = 300.0
    ttc_horizon_h: float = 48.0
    count: int = 0
    farms: list[ForecastFarmResponse] = Field(default_factory=list)


class ForecastProvenanceResponse(ApiModel):
    schema_version: str
    forecaster_implemented: bool = False
    training_status: str
    badge: str
    label: str
    requires_simulated_badge: bool = False
    trained_on_simulated: bool = False
    includes_simulated: bool = False
    training_sources: list[dict[str, Any]] = Field(default_factory=list)
    synthetic_dataset_count: int = 0
    synthetic_record_count: int = 0
    synthetic_datasets: list[dict[str, Any]] = Field(default_factory=list)
    unregistered_real_files: list[str] = Field(default_factory=list)
    manifest_file: str | None = None
    manifest_present: bool = False
    integration_point: str
    source: str
    model_name: str | None = None
    trained_at: str | None = None


# =====================================
# FORECAST EVALUATION AND EXPORT (S-18)
# =====================================


class ForecastSnapshotResponse(ApiModel):
    id: str
    farm_id: str
    forecast_timestamp: int | None = None
    target_timestamp: int | None = None
    horizon_s: int
    horizon_minutes: float
    predicted_moisture: float
    model_name: str
    model_version: str | None = None
    training_provenance: str
    source_reading_timestamp: int | None = None
    forecast_status: str
    quality_status: str
    source: str
    actual_moisture: float | None = None
    actual_timestamp: int | None = None
    match_status: str
    match_reason: str | None = None
    match_distance_s: float | None = None
    matched_at: int | None = None
    created_at: int | None = None


class ForecastSnapshotsResponse(ApiModel):
    generated_at: int
    count: int
    counts: dict[str, int] = Field(default_factory=dict)
    filters: dict[str, Any] = Field(default_factory=dict)
    status: str
    reason: str | None = None
    snapshots: list[ForecastSnapshotResponse] = Field(default_factory=list)


class ForecastEvaluationGroupResponse(ApiModel):
    farm_id: str
    horizon_s: int
    horizon_minutes: float
    training_provenance: str
    source: str
    model_name: str
    model_version: str | None = None
    sample_count: int = 0
    mae: float | None = None
    r2: float | None = None
    interval_start: int | None = None
    interval_end: int | None = None
    status: str = "unavailable"
    reason: str | None = None


class ForecastOfflineValidationResponse(ApiModel):
    farm_id: str
    horizon_s: int
    horizon_minutes: float
    model_name: str
    model_version: str | None = None
    training_provenance: str
    evaluation_source: str
    sample_count: int = 0
    mae: float | None = None
    r2: float | None = None
    interval_start: int | None = None
    interval_end: int | None = None
    persistence_baseline: dict[str, Any] | None = None
    trained_at: str | None = None
    status: str = "available"


class WeatherResponse(ApiModel):
    provider: str
    enabled: bool = True
    location: dict[str, Any] = Field(default_factory=dict)
    coordinates: dict[str, Any] = Field(default_factory=dict)
    latitude: float | None = None
    longitude: float | None = None
    timezone: str
    timezone_abbreviation: str | None = None
    utc_offset_seconds: int | None = None
    provider_status: str
    status: str
    cache_age_s: float | None = None
    cache_ttl_s: float
    stale_after_s: float
    last_successful_fetch: int | None = None
    last_successful_fetch_iso: str | None = None
    last_attempted_fetch: int | None = None
    last_attempted_fetch_iso: str | None = None
    error_reason: str | None = None
    error_category: str | None = None
    error_message: str | None = None
    hourly: list[dict[str, Any]] = Field(default_factory=list)
    current: dict[str, Any] | None = None
    derived_rain_feature: dict[str, Any] = Field(default_factory=dict)
    feature: dict[str, Any] = Field(default_factory=dict)
    attribution: str
    source: str
    simulated: bool = False
    generated_at: int
    weather_intelligence: dict[str, Any] = Field(default_factory=dict)
    insights: list[dict[str, Any]] = Field(default_factory=list)


class ReservoirForecastResponse(ApiModel):
    version: str
    method: str
    reservoir_id: str
    generated_at: int
    generated_at_iso: str | None = None
    last_update: int
    last_update_iso: str | None = None
    status: str
    available: bool
    trustworthy: bool
    reason: str | None = None
    reason_code: str | None = None
    reason_detail: str | None = None
    configuration_error: str | None = None
    reserve_floor_pct: float | None = None
    reserve_floor_source: str | None = None
    reserve_floor: dict[str, Any] = Field(default_factory=dict)
    horizon_h: float
    window_minutes: float
    current_level_pct: float | None = None
    current_level_timestamp: int | None = None
    current_level_iso: str | None = None
    input_timestamp: int | None = None
    input_age_s: float | None = None
    input_timestamps: list[int] = Field(default_factory=list)
    data_quality: str
    stale: bool
    sample_count: int
    observation_window_s: float
    observation_span_s: float
    rate_unit: str
    depletion_rate_pp_per_hour: float | None = None
    net_depletion_rate_pp_per_hour: float | None = None
    net_depletion_rate_unit: str
    depletion_rate: float | None = None
    litres_per_hour: float | None = None
    volume_basis: str
    volume_mapping: dict[str, Any] = Field(default_factory=dict)
    time_to_floor_hours: float | None = None
    estimated_hours_to_reserve_floor: float | None = None
    crossing_timestamp: int | None = None
    crossing_timestamp_iso: str | None = None
    crossing_iso: str | None = None
    horizon_exceeded: bool = False
    confidence: str
    residual_mad_pp: float | None = None
    trend_unstable: bool = False
    predicts_reserve_breach: bool = False
    predicts_reserve_floor_breach: bool = False
    predicts_reserve_breach_before_refill: bool = False
    drought_decision: bool = False
    decision_reason: str | None = None
    no_known_refill: bool = False
    drought: dict[str, Any] | None = None
    expected_refill: dict[str, Any] = Field(default_factory=dict)
    replenishment: dict[str, Any] = Field(default_factory=dict)
    pump: dict[str, Any] = Field(default_factory=dict)
    sampling: dict[str, Any] = Field(default_factory=dict)


class ForecastEvaluationResponse(ApiModel):
    generated_at: int
    status: str
    reason: str | None = None
    counts: dict[str, int] = Field(default_factory=dict)
    matching: dict[str, Any] | None = None
    filters: dict[str, Any] = Field(default_factory=dict)
    groups: list[ForecastEvaluationGroupResponse] = Field(default_factory=list)
    matches: list[ForecastSnapshotResponse] = Field(default_factory=list)
    offline_validation: list[ForecastOfflineValidationResponse] = Field(default_factory=list)


# =====================================
# AGENT GRAPH (S-22)
# =====================================


class AgentDecisionResponse(ApiModel):
    cycle_id: str
    trigger: str
    status: str
    started_at: float
    observed_at: float | None = None
    executed_at: float | None = None
    finished_at: float | None = None
    duration_ms: float | None = None
    active_node: str | None = None
    mode: str | None = None
    provenance: str = "UNKNOWN"
    snapshot_ref: str | None = None
    world: dict[str, Any] | None = None
    resource: dict[str, Any] = Field(default_factory=dict)
    forecast: dict[str, Any] = Field(default_factory=dict)
    policy: dict[str, Any] = Field(default_factory=dict)
    urgency: dict[str, Any] = Field(default_factory=dict)
    proposals: list[dict[str, Any]] = Field(default_factory=list)
    plan: dict[str, Any] | None = None
    safety: dict[str, Any] | None = None
    commands: list[dict[str, Any]] = Field(default_factory=list)
    explanation: dict[str, Any] | None = None
    advice: dict[str, Any] | None = None
    node_results: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    already_recorded: bool = False


class AgentDecisionListResponse(ApiModel):
    count: int
    total: int
    decisions: list[dict[str, Any]] = Field(default_factory=list)


class AgentGraphStatusResponse(ApiModel):
    available: bool
    engine: str
    graph_version: str
    llm_enabled: bool = False
    nodes: list[str] = Field(default_factory=list)
    state_schema: str
    execution: dict[str, Any] = Field(default_factory=dict)
    latest: dict[str, Any] | None = None
    latest_record: dict[str, Any] | None = None
    counts: dict[str, int] = Field(default_factory=dict)
    total: int = 0
    history_available: bool = True
    event: str = "decision"
    isolation: dict[str, Any] = Field(default_factory=dict)


class AgentRunRequest(ApiModel):
    trigger: str | None = Field(default=None, max_length=32)
    cycle_id: str | None = Field(default=None, max_length=64)
