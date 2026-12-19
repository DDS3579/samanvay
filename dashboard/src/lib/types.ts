/**
 * Wire types mirrored from backend/app/api/models.py and the WebSocket envelope
 * in backend/app/event_bus.py. Field names match the JSON exactly.
 */

export type ConnectionStateName = "online" | "offline" | "unknown";
export type DeploymentStatusName = "active" | "reserved";
export type NodeTypeName = "farm" | "reservoir";

export interface MeasurementSnapshot {
  metric: string;
  value: number | null;
  raw: number | null;
  unit: string;
  received_at: number | null;
  age_seconds: number | null;
  quality: string;
  calibrated: boolean;
  raw_unit?: string | null;
  calibrated_value?: number | null;
  calibrated_unit?: string | null;
  calibration_id?: string | null;
  calibration_version?: number | null;
  quality_reason?: string | null;
}

export interface NodeSnapshot {
  node_id: string;
  node_type: NodeTypeName;
  deployment_status: DeploymentStatusName;
  connection_state: ConnectionStateName;
  last_seen: number | null;
  last_status_seen?: number | null;
  last_telemetry_seen?: number | null;
  seconds_since_last_seen: number | null;
  uptime_s: number | null;
  firmware_version: string | null;
  ip: string | null;
  rssi: number | null;
  last_seq: number | null;
  metric_count: number;
}

export interface NodeWithMetrics extends NodeSnapshot {
  metrics: MeasurementSnapshot[];
}

export interface DeploymentSnapshot {
  farm_capacity: number;
  active_farm_ids: string[];
  reserved_farm_ids: string[];
  reservoir_node_id: string;
}

export interface FeatureAvailability {
  available: boolean;
  reason: string | null;
}

export interface IntelligenceSnapshot {
  decision: FeatureAvailability;
  forecast: FeatureAvailability;
  urgency: FeatureAvailability;
  alerts: FeatureAvailability;
}

export interface MqttSnapshot {
  connected: boolean;
  host: string | null;
  port: number | null;
  error: string | null;
}

export interface DatabaseSnapshot {
  connected: boolean;
}

export interface WorldSnapshot {
  project: string;
  version: string;
  timestamp: number;
  mode: string;
  active_pack: string;
  deployment: DeploymentSnapshot;
  mqtt: MqttSnapshot;
  database: DatabaseSnapshot;
  farms: NodeWithMetrics[];
  reservoir: NodeWithMetrics | null;
  intelligence: IntelligenceSnapshot;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  project: string;
  version: string;
  stage: string;
  mqtt: MqttSnapshot;
  database: DatabaseSnapshot;
  active_pack: string;
  mode: string;
  timestamp: number;
}

export interface NodeListResponse {
  count: number;
  nodes: NodeSnapshot[];
}

export interface ReadingRecord {
  id: number;
  ts: number;
  node_id: string;
  metric: string;
  raw: number | null;
  value: number | null;
  unit: string;
  quality: string;
  raw_unit?: string | null;
  calibrated?: boolean;
  calibrated_value?: number | null;
  calibrated_unit?: string | null;
  calibration_id?: string | null;
  calibration_version?: number | null;
  quality_reason?: string | null;
}

export interface EventEnvelope {
  event_id: number;
  event: string;
  timestamp: number;
  data: unknown;
}

/** Events CP0 confirmed as implemented. Everything else is ignored. */
export const IMPLEMENTED_EVENTS = [
  "state_update",
  "reading",
  "node_status",
  "ack",
  "alert",
  "alert_update",
  "urgency_update",
  "allocation_preview",
  "sim_state",
  "sim_started",
  "sim_paused",
  "sim_resumed",
  "sim_stopped",
  "sim_fault",
  "sim_reset",
  "safety_result",
  "safety_alert",
  "control_mode_changed",
  "drought_mode_changed",
  "reservoir_forecast_update",
  "weather_update",
  "kill_switch_activated",
  "kill_switch_released",
  "kill_switch_stop_update",
  "decision",
  "advice_new",
] as const;

export type ImplementedEventName = (typeof IMPLEMENTED_EVENTS)[number];

export interface ReadingEventData {
  node_id: string;
  metric: string;
  value: number | null;
  unit: string;
  quality: string;
  raw?: number | null;
  calibrated?: boolean;
  calibration_id?: string | null;
  calibration_version?: number | null;
  quality_reason?: string | null;
}

export interface NodeStatusEventData {
  node_id: string;
  state: "online" | "offline";
  last_seen: number;
}

export interface AckEventData {
  cmd_id: string;
  node_id: string;
  state: "received" | "started" | "done" | "rejected" | "expired";
  pump_on: boolean;
  reason?: string | null;
}

export interface ApiErrorBody {
  error: string;
  code: string;
}

// =====================================
// ALERTS (S-09)
// =====================================

export type AlertSeverityName = "critical" | "warning" | "info";
export type AlertStatusName = "active" | "acknowledged" | "resolved";

export interface AlertRecord {
  id: string;
  type: string;
  severity: AlertSeverityName;
  status: AlertStatusName;
  title: string;
  description: string;
  node_id: string | null;
  metric: string | null;
  dedupe_key: string;
  created_at: number;
  last_observed_at: number;
  acknowledged_at: number | null;
  acknowledged_by: string | null;
  resolved_at: number | null;
  evidence: Record<string, unknown>;
  suggested_action: string;
  source: string;
  provenance: string;
}

export interface AlertsResponse {
  count: number;
  alerts: AlertRecord[];
}

export interface AlertCounts {
  active: number;
  acknowledged: number;
  open: number;
  critical: number;
  warning: number;
  info: number;
}

// =====================================
// NODE HEALTH (S-09)
// =====================================

export interface NodeHealthRecord {
  node_id: string;
  node_type: NodeTypeName;
  deployment_status: DeploymentStatusName;
  connection_state: ConnectionStateName;
  health: "healthy" | "attention" | "stale" | "offline" | "reserved" | "unknown";
  last_contact_at: number | null;
  last_telemetry_at: number | null;
  last_status_at: number | null;
  telemetry_age_seconds: number | null;
  telemetry_freshness: "fresh" | "stale" | "unknown";
  firmware_version: string | null;
  ip: string | null;
  rssi: number | null;
  uptime_s: number | null;
  last_seq: number | null;
  metric_quality: Record<string, number>;
  worst_quality: string | null;
  calibrated_metric_count: number;
  open_alert: string | null;
  reasons: string[];
  provenance: string;
  freshness_threshold_s: number;
}

export interface NodeStatusResponse {
  count: number;
  checked_at: number;
  freshness_threshold_s: number;
  nodes: NodeHealthRecord[];
}

// =====================================
// HISTORICAL ANALYTICS (S-09)
// =====================================

export interface SeriesPoint {
  kind: "sample" | "bucket";
  ts: number;
  end_ts: number | null;
  value: number | null;
  raw: number | null;
  quality: string;
  samples: number;
  min: number | null;
  max: number | null;
  avg: number | null;
}

export interface SeriesGap {
  start: number;
  end: number;
}

export interface SeriesGroup {
  unit: string;
  raw_unit: string | null;
  calibrated: boolean;
  calibration_id: string | null;
  calibration_version: number | null;
  point_count: number;
  sample_count: number;
  invalid_count: number;
  min: number | null;
  max: number | null;
  points: SeriesPoint[];
  gaps: SeriesGap[];
}

export interface SeriesResponse {
  node_id: string;
  metric: string;
  start: number;
  end: number;
  requested_bucket_seconds: number;
  bucket_seconds: number;
  limit: number;
  gap_threshold_seconds: number;
  provenance: string;
  sample_count: number;
  point_count: number;
  invalid_count: number;
  first_ts: number | null;
  last_ts: number | null;
  series: SeriesGroup[];
}

export interface AnalyticsEvent {
  id: string;
  ts: number;
  kind: string;
  severity: string;
  title: string;
  description: string;
  source: string;
  node_id: string | null;
  details: Record<string, unknown>;
}

export interface AnalyticsEventsResponse {
  count: number;
  start: number;
  end: number;
  events: AnalyticsEvent[];
}

/** The WebSocket alert payload has the same shape as the REST record. */
export type AlertEventData = AlertRecord;

// =====================================
// URGENCY (S-10)
// =====================================

export type UrgencyStatusName = "scored" | "insufficient_data" | "reserved";
export type UrgencyBandName = "low" | "moderate" | "high" | "critical";

export interface UrgencyComponent {
  value: number | null;
  weight: number | null;
  available: boolean;
  reason: string | null;
}

export interface UrgencyPolicyValues {
  pack: string;
  target: number | null;
  critical: number | null;
  wilt: number | null;
  sensitivity: number | null;
  horizon_h: number;
  weights: Record<string, number> | null;
  bands: Record<string, number> | null;
}

export interface UrgencyMoisture {
  value: number | null;
  unit: string;
  quality: string;
  calibrated: boolean;
  received_at: number | null;
  calibration_id: string | null;
  calibration_version: number | null;
}

export interface UrgencyTrend {
  method: string;
  window_s: number;
  available: boolean;
  reason: string | null;
  ttc_reason: string | null;
  sample_count: number;
  observation_start: number | null;
  observation_end: number | null;
  slope: number | null;
  slope_unit: string;
  ttc_hours: number | null;
  source?: string | null;
  model?: string | null;
  forecast_generated_at?: number | null;
}

export interface UrgencyWatering {
  available: boolean;
  completed_at: number;
  hours_since: number;
  evidence: string;
  command_id: string;
}

export interface UrgencyRain {
  available: boolean;
  applied: boolean;
  reason: string | null;
  probability_pct: number | null;
  source: string | null;
  observed_at: number | null;
  discount: Record<string, number> | null;
  probability_condition_met: boolean | null;
  moisture_condition_met: boolean | null;
  score_before: number | null;
  score_after: number | null;
}

export interface UrgencyNodeRecord {
  node_id: string;
  node_type: string;
  deployment_status: DeploymentStatusName;
  status: UrgencyStatusName;
  score: number | null;
  band: UrgencyBandName | null;
  components: Record<string, UrgencyComponent>;
  reasons: string[];
  policy: UrgencyPolicyValues;
  moisture: UrgencyMoisture | null;
  trend: UrgencyTrend | null;
  watering: UrgencyWatering | null;
  rain: UrgencyRain;
  provenance: string;
  generated_at: number;
}

export interface UrgencyPayload {
  generated_at: number;
  active_pack: string;
  method: string;
  provenance: string;
  policy: Record<string, unknown> | null;
  count: number;
  scored_count: number;
  nodes: UrgencyNodeRecord[];
}

export type UrgencyEventData = Omit<UrgencyPayload, "policy">;

// =====================================
// ALLOCATION PREVIEW (S-11)
// =====================================

export interface AllocationResource {
  volume_l: number | null;
  available: boolean;
  source: string | null;
  reason: string | null;
  execution_status: string;
}

export interface AllocationBudget {
  volume_l: number | null;
  reserve_floor_l: number | null;
  available_l: number | null;
  allocated_l: number;
  remaining_l: number | null;
  source: string | null;
  reason: string | null;
}

export interface AllocationEntry {
  node_id: string;
  priority_rank: number | null;
  eligible: boolean;
  allocated: boolean;
  urgency_score: number | null;
  urgency_status: string;
  current_moisture: number | null;
  target_moisture: number | null;
  critical_moisture: number | null;
  pct_per_litre: number | null;
  requested_litres: number | null;
  allocated_litres: number;
  flow_lps: number | null;
  max_run_s: number | null;
  max_delivery_l: number | null;
  proposed_runtime_s: number | null;
  limiting_constraint: string | null;
  reason: string;
  detail: string | null;
  quality: string;
  provenance: string;
  execution_status: string;
}

export interface AllocationSummary {
  eligible_count: number;
  ineligible_count: number;
  allocated_count: number;
  not_allocated_count: number;
  total_available_l: number | null;
  total_allocated_l: number;
  unallocated_l: number | null;
}

export interface AllocationPreview {
  plan_id: string | null;
  generated_at: number;
  status: string;
  execution_status: string;
  pack: string;
  allocator_version: string | null;
  input_snapshot_at: number;
  policy: Record<string, unknown> | null;
  resource: AllocationResource | null;
  budget: AllocationBudget | null;
  consumers: AllocationEntry[];
  summary: AllocationSummary | null;
  constraints: string[];
  rain_deferral_available: boolean;
  error: string | null;
  provenance: string;
  urgency_generated_at?: number | null;
  urgency_method?: string | null;
}

export type AllocationEventData = AllocationPreview;

// =====================================
// COMMANDS (S-12, SIMULATION ONLY)
// =====================================

export type CommandLifecycleName =
  | "CREATED"
  | "SIMULATED_DISPATCHED"
  | "RECEIVED"
  | "STARTED"
  | "DONE"
  | "REJECTED"
  | "DEVICE_EXPIRED"
  | "START_TIMEOUT"
  | "COMPLETION_TIMEOUT"
  | "CANCELLED";

export type CommandAckStateName =
  | "received"
  | "started"
  | "done"
  | "rejected"
  | "expired";

export interface CommandRecord {
  cmd_id: string;
  node_id: string;
  actuator: string;
  command: "on" | "off";
  duration_s: number | null;
  allocation_plan_id: string | null;
  created_at: number | null;
  lifecycle_status: CommandLifecycleName;
  last_ack_state: CommandAckStateName | null;
  last_ack_at: number | null;
  dispatch_mode: string;
  dispatch_attempts: number;
  retry_count: number;
  last_dispatch_at: number | null;
  started_at: number | null;
  completed_at: number | null;
  completion_deadline: number | null;
  failure_reason: string | null;
  safety_evaluation_id: string | null;
  safety_outcome: string | null;
  provenance: string;
  execution_status: string;
  simulation_only: boolean;
}

export interface CommandsResponse {
  count: number;
  simulation_only: boolean;
  commands: CommandRecord[];
}

export interface ActuationCounts {
  CREATED: number;
  SIMULATED_DISPATCHED: number;
  RECEIVED: number;
  STARTED: number;
  DONE: number;
  REJECTED: number;
  DEVICE_EXPIRED: number;
  START_TIMEOUT: number;
  COMPLETION_TIMEOUT: number;
  CANCELLED: number;
}

export interface ActuationStatus {
  simulation_only: boolean;
  dispatch_mode: string;
  transport: string;
  transport_simulated: boolean;
  in_flight: number;
  counts: ActuationCounts;
  ack_window_s: number;
  completion_grace_s: number;
  max_retries: number;
}

export type CommandEventData = CommandRecord;

// =====================================
// SAFETY ENGINE (S-14, read-only)
// =====================================

export type SafetyOutcomeName = "ALLOW" | "CLAMP" | "BLOCK";
export type SafetyRuleStatusName =
  | "PASS"
  | "WARN"
  | "CLAMP"
  | "BLOCK"
  | "NOT_APPLICABLE"
  | "UNKNOWN";

export interface SafetyActuatorLimit {
  node_id: string;
  actuator_id: string;
  max_on_s: number;
}

export interface SafetyConfiguration {
  pack: string;
  pack_version: string;
  source: string | null;
  min_level_pct: number;
  soak_min: number;
  max_concurrent: number;
  saturation_pct: number;
  max_command_duration_s: number;
  protocol_max_duration_s: number;
  actuators: SafetyActuatorLimit[];
}

export interface SafetyKillSwitch {
  state: string;
  source: string | null;
  authoritative: boolean;
}

export interface SafetyCounts {
  total: number;
  allow: number;
  clamp: number;
  block: number;
}

export interface SafetyStatus {
  available: boolean;
  safety_engine_version: string;
  provenance: string;
  pack: string;
  pack_version: string;
  configuration_valid: boolean;
  configuration_errors: string[];
  configuration: SafetyConfiguration;
  kill_switch: SafetyKillSwitch;
  counts: SafetyCounts;
  open_safety_alerts: Record<string, number>;
  safety_alert_types: string[];
  deferred_to_s15: string[];
}

export interface SafetyRuleResult {
  rule_id: string;
  rule_name: string;
  status: SafetyRuleStatusName;
  reason_codes: string[];
  warnings: string[];
  evidence: Record<string, unknown>;
}

export interface SafetyEvaluation {
  evaluation_id: string;
  command_id: string | null;
  command_origin: string;
  node_id: string;
  actuator: string;
  command: "on" | "off";
  requested_duration_s: number | null;
  approved_duration_s: number | null;
  outcome: SafetyOutcomeName;
  rule_results: SafetyRuleResult[];
  failed_rule_ids: string[];
  warnings: string[];
  reason_codes: string[];
  evidence_snapshot: Record<string, unknown>;
  pack_id: string | null;
  configuration_version: string | null;
  pack_version: string | null;
  safety_engine_version: string;
  evaluated_at: number;
  provenance: string;
  simulation_only: boolean;
  dispatch_outcome: string | null;
  previous_evaluation_id: string | null;
}

export interface SafetyEvaluationsResponse {
  count: number;
  simulation_only: boolean;
  evaluations: SafetyEvaluation[];
}

export interface SafetyEvaluationQuery {
  nodeId?: string;
  outcome?: SafetyOutcomeName;
  commandId?: string;
  limit?: number;
}

// =====================================
// SIMULATION CONTROL (S-13)
// =====================================

export interface SimFault {
  id: string;
  type: string;
  node_id: string;
  sensor: string | null;
  start_s: number;
  duration_s: number;
  params: Record<string, unknown>;
  provenance?: string;
  state?: string;
  injected_at_s?: number | null;
  recovered_at_s?: number | null;
}

export interface SimPumpState {
  pump_on: boolean;
  active_cmd_id: string | null;
  remaining_s: number | null;
  flow_lps: number;
}

export interface SimReservoirState {
  volume_l: number;
  capacity_l: number;
  level_pct: number;
  geometry: string;
}

export interface SimWeather {
  air_temp_c: number;
  humidity_pct: number;
  rain_mm_per_hour: number;
  heatwave: boolean;
  forecast_probability_pct: number | null;
}

export interface SimStatus {
  simulation_mode: boolean;
  available: boolean;
  provenance: string;
  simulation_only: boolean;
  state: string;
  error?: string | null;
  last_error?: string | null;
  run_id?: string | null;
  scenario_id?: string | null;
  seed?: number | null;
  speed: number;
  paused: boolean;
  virtual_now?: number | null;
  virtual_start?: number | null;
  elapsed_s: number;
  duration_s?: number | null;
  remaining_s?: number | null;
  active_nodes: string[];
  active_faults: SimFault[];
  fault_timeline: SimFault[];
  pumps: Record<string, SimPumpState>;
  reservoir: SimReservoirState | null;
  weather: SimWeather | null;
  simulation_config_version?: string | null;
}

export interface SimScenario {
  id: string;
  name: string;
  description: string;
  provenance: string;
  duration_s: number;
  seed: number;
  default_speed: number;
  active_farms: string[];
  active_nodes: string[];
  faults: SimFault[];
  start_epoch_s?: number | null;
  simulation_config_version?: string | null;
}

export interface SimScenariosResponse {
  count: number;
  provenance: string;
  scenarios: SimScenario[];
}

// =====================================
// CONTROL PLANE (S-15)
// =====================================

export type OperatingModeName = "AUTO" | "MANUAL" | "OBSERVE";

export interface ControlModeState {
  mode: OperatingModeName;
  mode_valid: boolean;
  previous_mode: string | null;
  changed_at: number | null;
  reason: string | null;
  actor: string | null;
  source: string;
}

export interface ControlDroughtState {
  active: boolean;
  activated_at: number | null;
  activation_reason: string | null;
  activation_source: string | null;
  evidence: Record<string, unknown>;
  reserve_escalation_status: string;
  configuration_complete: boolean;
  normal_reserve_floor_l: number | null;
  effective_reserve_floor_l: number | null;
  configured_drought_reserve_floor_l: number | null;
  critical_only: boolean;
  forecast_status: string;
  forecast_reason?: string | null;
  forecast_decision_reason?: string | null;
  operator_suppressed: boolean;
  deactivated_at: number | null;
  deactivation_reason: string | null;
  deactivation_actor: string | null;
}

export interface ControlStopRequest {
  node_id: string;
  actuator: string;
  cmd_id: string | null;
  request_id: string;
  status: string;
  dispatched_at: number | null;
  acknowledged_at: number | null;
  confirmed_at: number | null;
  detail: string | null;
  pump_on_at_check: boolean | null;
}

export interface ControlKillSwitchState {
  state: "on" | "off" | "unknown";
  active: boolean | null;
  commissioned: boolean;
  authoritative: boolean;
  event_id: string | null;
  activated_at: number | null;
  released_at: number | null;
  trigger_source: string | null;
  activation_reason: string | null;
  release_reason: string | null;
  release_actor: string | null;
  all_confirmed: boolean;
  stop_requests: ControlStopRequest[];
  source: string;
}

export interface ControlPumpState {
  node_id: string;
  actuator: string;
  pump_on: boolean | null;
  state_known: boolean;
  active_cmd_id: string | null;
  simulation_provider: boolean;
}

export interface ControlStatus {
  simulation_only: boolean;
  provenance: string;
  mode: ControlModeState;
  drought: ControlDroughtState;
  kill_switch: ControlKillSwitchState;
  pumps: ControlPumpState[];
  already_active?: boolean;
}

export interface ControlManualResponse {
  accepted: boolean;
  idempotent: boolean;
  safety_outcome: string | null;
  lifecycle_status: string | null;
  blocked_reason: string | null;
  dispatched: boolean;
  command: CommandRecord;
  simulation_only: boolean;
}

export interface ControlHistory {
  simulation_only: boolean;
  mode_transitions: Array<Record<string, unknown>>;
  drought_transitions: Array<Record<string, unknown>>;
  kill_switch_events: Array<Record<string, unknown>>;
}

// =====================================
// FORECAST PROVENANCE (S-16)
// =====================================

export type ForecastProvenanceBadgeName =
  | "trained_on_simulated"
  | "includes_simulated"
  | "trained_on_real"
  | "not_trained"
  | "unknown";

export interface ForecastSyntheticDatasetSummary {
  metadata_file: string;
  dataset_file: string;
  provenance: string;
  farm_ids: string[];
  seeds: number[];
  scenarios: string[];
  record_count: number;
  valid_count: number;
  invalid_or_missing: number;
  simulation_duration_days: number | null;
  generation_timestamp: string | null;
}

export interface ForecastProvenance {
  schema_version: string;
  forecaster_implemented: boolean;
  training_status: string;
  badge: ForecastProvenanceBadgeName;
  label: string;
  requires_simulated_badge: boolean;
  trained_on_simulated: boolean;
  includes_simulated: boolean;
  training_sources: Array<Record<string, unknown>>;
  synthetic_dataset_count: number;
  synthetic_record_count: number;
  synthetic_datasets: ForecastSyntheticDatasetSummary[];
  unregistered_real_files: string[];
  manifest_file: string | null;
  manifest_present: boolean;
  integration_point: string;
  source: string;
  model_name?: string | null;
  trained_at?: string | null;
}

// =====================================
// FORECASTER (S-17)
// =====================================

export interface ForecastOutput {
  value: number | null;
  model: string;
  status: string;
  clipped: boolean;
  raw_value: number | null;
  bounds: Record<string, number>;
  warning: string | null;
  reason: string | null;
  fallback_reason: string | null;
}

export interface ForecastTrainingProvenance {
  provenance: string;
  sources: Array<Record<string, unknown>>;
  badge: ForecastProvenanceBadgeName;
  label: string;
  trained_on_simulated: boolean;
  includes_simulated: boolean;
  trained_on_real: boolean;
}

export interface ForecastFarm {
  farm_id: string;
  configured: boolean;
  deployment_status: DeploymentStatusName;
  status: string;
  status_reason: string | null;
  reasons: string[];
  forecast_timestamp: number;
  last_input_timestamp: number | null;
  current_moisture: number | null;
  current_calibrated_moisture: number | null;
  moisture_unit: string;
  critical_threshold: number | null;
  wilt_threshold: number | null;
  m_min: number | null;
  target_moisture: number | null;
  predicted_moisture_30m: number | null;
  predicted_moisture_60m: number | null;
  forecast_30m: ForecastOutput;
  forecast_60m: ForecastOutput;
  ttc_hours: number | null;
  ttc_status: string;
  ttc_reason: string | null;
  ttc_model: string | null;
  ttc_source: Record<string, unknown>;
  selected_model: Record<string, string>;
  model_training_timestamp: number | null;
  model_version: string | null;
  validation_metrics: Record<string, unknown>;
  training_provenance: ForecastTrainingProvenance;
  data_quality: Record<string, unknown>;
  prediction_bounds: Record<string, number>;
  clipping_warning: boolean;
  warnings: string[];
}

export interface ForecastResponse {
  generated_at: number;
  active_pack: string;
  forecast_version: string;
  model_name: string;
  weather_available: boolean;
  rain_probability_available: boolean;
  feature_schema: string[];
  rain_feature_schema: string[];
  prediction_bounds: Record<string, number>;
  ttc_step_s: number;
  ttc_horizon_h: number;
  count: number;
  farms: ForecastFarm[];
}

export interface WeatherHourly {
  timestamp: number;
  timestamp_iso: string;
  time_local: string;
  temperature_c: number | null;
  precipitation_probability_pct: number | null;
  precipitation_mm: number | null;
}

export interface WeatherRainFeature {
  available: boolean;
  value: number | null;
  unit: string;
  aggregation: string;
  method: string;
  window_hours: number;
  periods: WeatherHourly[];
  source: string | null;
  provider: string | null;
  forecast_created_at: number | null;
  forecast_created_at_iso?: string | null;
  forecast_age_s?: number | null;
  freshness: string;
  status: string;
  stale: boolean;
  reason: string | null;
  note?: string;
}

export interface WeatherInsight {
  id: string;
  type: string;
  severity: string;
  created_at: number;
  valid_from: number;
  valid_until: number;
  expires_at: number;
  location: Record<string, unknown>;
  supporting_timestamps: number[];
  evidence: Record<string, unknown>;
  units: Record<string, string>;
  source: string;
  provider: string;
  provenance: string;
  simulated: boolean;
  freshness: Record<string, unknown>;
  confidence: Record<string, unknown>;
  evidence_quality: string;
  summary: string;
  reason_codes: string[];
  status: string;
}

export interface WeatherProviderIssue {
  type: string;
  category: string;
  severity: string;
  summary: string;
  provider: string;
  provider_status: string;
  reason: string;
  is_weather_risk: boolean;
}

export interface WeatherRainfallIntelligence {
  available: boolean;
  outlook: string;
  reason: string | null;
  max_probability_6h_pct: number | null;
  expected_precipitation_6h_mm: number | null;
  expected_precipitation_12h_mm: number | null;
  expected_precipitation_24h_mm: number | null;
  max_probability_24h_pct?: number | null;
  highest_probability_hours?: Array<{ timestamp: number; probability_pct: number }>;
  rainfall_window?: {
    available?: boolean;
    start?: number;
    start_iso?: string;
    end?: number;
    end_iso?: string;
    duration_hours?: number;
    max_probability_pct?: number | null;
    expected_precipitation_mm?: number | null;
    reason?: string;
  };
  low_rainfall_outlook?: boolean;
  [key: string]: unknown;
}

export interface WeatherTemperatureIntelligence {
  available: boolean;
  current_c: number | null;
  expected_6h_c: number | null;
  expected_12h_c: number | null;
  daily_min_c: number | null;
  daily_max_c: number | null;
  trend_6h_c: number | null;
  trend_direction: string;
  heat_conditions: boolean;
  heat_threshold_c: number | null;
  heat_window_max_c: number | null;
  [key: string]: unknown;
}

export interface WeatherIntelligenceData {
  schema_version?: string;
  available: boolean;
  status: string;
  reason: string | null;
  evaluated_at?: number;
  location?: Record<string, unknown>;
  provider?: string;
  source?: string;
  simulated?: boolean;
  provenance?: string;
  freshness?: Record<string, unknown>;
  provider_issue?: WeatherProviderIssue | null;
  thresholds?: Record<string, unknown>;
  rainfall?: WeatherRainfallIntelligence;
  temperature?: WeatherTemperatureIntelligence;
  trends?: Array<Record<string, unknown>>;
  insights?: WeatherInsight[];
  evidence_quality?: string;
  [key: string]: unknown;
}

export interface WeatherData {
  provider: string;
  enabled: boolean;
  location: { name: string; timezone: string };
  coordinates: {
    latitude: number;
    longitude: number;
    requested_latitude?: number;
    requested_longitude?: number;
  };
  latitude: number | null;
  longitude: number | null;
  timezone: string;
  timezone_abbreviation: string | null;
  utc_offset_seconds: number | null;
  provider_status: string;
  status: string;
  cache_age_s: number | null;
  cache_ttl_s: number;
  stale_after_s: number;
  last_successful_fetch: number | null;
  last_successful_fetch_iso?: string | null;
  last_attempted_fetch: number | null;
  last_attempted_fetch_iso?: string | null;
  error_reason: string | null;
  error_category: string | null;
  error_message: string | null;
  hourly: WeatherHourly[];
  current: WeatherHourly | null;
  derived_rain_feature: WeatherRainFeature;
  feature: WeatherRainFeature;
  attribution: string;
  source: string;
  simulated: boolean;
  generated_at: number;
  weather_intelligence?: WeatherIntelligenceData;
  insights?: WeatherInsight[];
}

export interface ReservoirForecast {
  version: string;
  method: string;
  reservoir_id: string;
  generated_at: number;
  generated_at_iso?: string | null;
  last_update: number;
  last_update_iso?: string | null;
  status: string;
  available: boolean;
  trustworthy: boolean;
  reason?: string | null;
  reason_code?: string | null;
  reason_detail?: string | null;
  configuration_error?: string | null;
  reserve_floor_pct: number | null;
  reserve_floor_source?: string | null;
  reserve_floor?: Record<string, unknown>;
  horizon_h: number;
  window_minutes: number;
  current_level_pct: number | null;
  current_level_timestamp?: number | null;
  current_level_iso?: string | null;
  input_timestamp?: number | null;
  input_age_s?: number | null;
  input_timestamps?: number[];
  data_quality: string;
  stale: boolean;
  sample_count: number;
  observation_window_s?: number;
  observation_span_s?: number;
  rate_unit: string;
  depletion_rate_pp_per_hour: number | null;
  net_depletion_rate_pp_per_hour: number | null;
  net_depletion_rate_unit: string;
  depletion_rate?: number | null;
  litres_per_hour: number | null;
  volume_basis: "percentage" | "litres" | string;
  volume_mapping?: Record<string, unknown>;
  time_to_floor_hours: number | null;
  estimated_hours_to_reserve_floor?: number | null;
  crossing_timestamp?: number | null;
  crossing_timestamp_iso?: string | null;
  crossing_iso?: string | null;
  horizon_exceeded?: boolean;
  confidence: string;
  residual_mad_pp?: number | null;
  trend_unstable?: boolean;
  predicts_reserve_breach?: boolean;
  predicts_reserve_floor_breach?: boolean;
  predicts_reserve_breach_before_refill?: boolean;
  drought_decision?: boolean;
  decision_reason?: string | null;
  no_known_refill?: boolean;
  drought?: ControlDroughtState | null;
  drought_mode_active?: boolean;
  drought_activation_reason?: string | null;
  drought_activation_source?: string | null;
  expected_refill?: {
    available: boolean;
    status: string;
    expected_refill_at?: number | null;
    expected_refill_iso?: string | null;
    source?: string | null;
    evidence?: unknown;
    reason?: string | null;
  };
  replenishment?: Record<string, unknown>;
  pump?: Record<string, unknown>;
  sampling?: Record<string, unknown>;
}

export interface ForecastSnapshot {
  id: string;
  farm_id: string;
  forecast_timestamp: number | null;
  target_timestamp: number | null;
  horizon_s: number;
  horizon_minutes: number;
  predicted_moisture: number;
  model_name: string;
  model_version: string | null;
  training_provenance: string;
  source_reading_timestamp: number | null;
  forecast_status: string;
  quality_status: string;
  source: string;
  actual_moisture: number | null;
  actual_timestamp: number | null;
  match_status: string;
  match_reason: string | null;
  match_distance_s: number | null;
  matched_at: number | null;
  created_at: number | null;
}

export interface ForecastSnapshotsResponse {
  generated_at: number;
  count: number;
  counts: Record<string, number>;
  filters: Record<string, unknown>;
  status: string;
  reason: string | null;
  snapshots: ForecastSnapshot[];
}

export interface ForecastEvaluationGroup {
  farm_id: string;
  horizon_s: number;
  horizon_minutes: number;
  training_provenance: string;
  source: string;
  model_name: string;
  model_version: string | null;
  sample_count: number;
  mae: number | null;
  r2: number | null;
  interval_start: number | null;
  interval_end: number | null;
  status: string;
  reason: string | null;
}

export interface ForecastOfflineValidation {
  farm_id: string;
  horizon_s: number;
  horizon_minutes: number;
  model_name: string;
  model_version: string | null;
  training_provenance: string;
  evaluation_source: string;
  sample_count: number;
  mae: number | null;
  r2: number | null;
  interval_start: number | null;
  interval_end: number | null;
  persistence_baseline: Record<string, unknown> | null;
  trained_at: string | null;
  status: string;
}

export interface ForecastEvaluationResponse {
  generated_at: number;
  status: string;
  reason: string | null;
  counts: Record<string, number>;
  matching: Record<string, unknown> | null;
  filters: Record<string, unknown>;
  groups: ForecastEvaluationGroup[];
  matches: ForecastSnapshot[];
  offline_validation: ForecastOfflineValidation[];
}

export type ForecastExportKind = "overlay" | "accuracy" | "summary";

// =====================================
// BENCHMARK (S-21)
// =====================================

export type BenchPolicyName =
  | "fixed_timer"
  | "equal_split"
  | "threshold_only"
  | "samanvay";

export type BenchScenarioName =
  | "normal_week"
  | "drought"
  | "heatwave"
  | "rain_forecast"
  | "sensor_failure";

export interface BenchMetricStat {
  available: boolean;
  mean: number | null;
  std: number | null;
  min: number | null;
  max: number | null;
  n: number;
  unit?: string;
  reason?: string | null;
  [key: string]: unknown;
}

export interface BenchResponseStat extends BenchMetricStat {
  eligible_episodes?: number;
  responded_episodes?: number;
  no_response_episodes?: number;
  coverage?: number | null;
  runs_with_response?: number;
}

export interface BenchFairnessStat extends BenchMetricStat {
  available_runs?: number;
  undefined_runs?: number;
  farms_positive_demand?: number[];
}

export interface BenchPredictionHorizon {
  available: boolean;
  mae: number | null;
  seed_mean_mae?: number | null;
  std: number | null;
  n_seeds: number;
  matched_samples: number;
  unmatched_samples: number;
  horizon_minutes?: number;
  reason?: string | null;
}

export interface BenchPredictionAggregate {
  available: boolean;
  unit?: string;
  reason?: string | null;
  runs_with_prediction?: number;
  horizons_s: Record<string, BenchPredictionHorizon>;
}

export interface BenchScenarioPolicyAggregate {
  scenario: string;
  policy: string;
  run_count: number;
  completed_count: number;
  failed_count: number;
  water_used_l: BenchMetricStat;
  crop_stress_hours: BenchMetricStat;
  jain_fairness: BenchFairnessStat;
  response_time_to_critical: BenchResponseStat;
  prediction_error: BenchPredictionAggregate;
}

export interface BenchOverallAggregate {
  policy: string;
  completed_count: number;
  water_used_l: BenchMetricStat;
  crop_stress_hours: BenchMetricStat;
  jain_fairness: BenchFairnessStat;
  response_time_to_critical: BenchResponseStat;
  prediction_error: BenchPredictionAggregate;
}

export interface BenchExperimentSummary {
  experiment_id: string;
  status: string;
  config?: Record<string, unknown>;
  config_version?: string;
  started_at?: string | null;
  ended_at?: string | null;
  expected_runs?: number;
  completed_runs?: number;
  failed_runs?: number;
  provenance?: string;
}

export interface BenchRunRecord {
  run_id?: string;
  experiment_id?: string;
  scenario: string;
  policy: string;
  seed: number;
  status: string;
  errors?: string[];
  started_at?: string;
  ended_at?: string;
  simulation_duration_s?: number | null;
  simulated_elapsed_s?: number;
  provenance?: string;
  configuration_version?: string;
  metrics?: Record<string, unknown>;
  safety_outcomes?: Record<string, unknown>;
  forecast_provenance?: Record<string, unknown>;
  data_quality_notes?: string[];
}

export interface BenchResultsResponse {
  experiment_id: string | null;
  status: string;
  config?: {
    scenarios?: string[];
    policies?: string[];
    seeds?: number[];
    duration_s?: number | null;
    speed?: number;
    decision_interval_s?: number;
    step_s?: number;
    [key: string]: unknown;
  };
  config_version?: string;
  started_at?: string | null;
  ended_at?: string | null;
  expected_runs?: number;
  completed_runs?: number;
  failed_runs?: number;
  provenance?: string;
  seeds?: number[];
  scenarios?: string[];
  policies?: string[];
  filters?: Record<string, unknown>;
  experiments?: BenchExperimentSummary[];
  runs: BenchRunRecord[];
  run_count: number;
  total_run_count?: number;
  aggregates: {
    by_scenario_policy: BenchScenarioPolicyAggregate[];
    overall: BenchOverallAggregate[];
  };
  aggregates_scope?: string;
  isolation?: Record<string, unknown>;
}

export interface BenchRunStartResponse extends BenchExperimentSummary {
  non_blocking?: boolean;
  resource?: string;
}

// =====================================
// AGENT GRAPH (S-22)
// =====================================

export type AgentProposalStatus = "valid" | "unavailable" | "rejected" | "error";

export interface AgentProposalValues {
  request_l?: number | null;
  urgency?: number | null;
  band?: string | null;
  moisture_pct?: number | null;
  air_temperature_c?: number | null;
  humidity_pct?: number | null;
  rain_probability_pct?: number | null;
  [key: string]: unknown;
}

export interface AgentProposalRecord {
  agent: string;
  target_type: string;
  target_id: string;
  proposal_type: string;
  proposed_values: AgentProposalValues;
  reason_codes: string[];
  evidence: Record<string, unknown>;
  forecast_refs: Record<string, unknown>;
  evidence_quality: string;
  provenance: string;
  timestamp: number;
  status: AgentProposalStatus | string;
  recommendation?: string | null;
  validation_errors: string[];
}

export interface AgentNodeResult {
  node: string;
  status: string;
  started_at: number;
  duration_ms: number;
  summary: Record<string, unknown>;
  error?: string | null;
}

export interface AgentGraphError {
  node: string;
  code: string;
  message: string;
}

export interface AgentPlanConsumer {
  node_id: string;
  allocated?: boolean;
  eligible?: boolean;
  reason?: string | null;
  detail?: string | null;
  limiting_constraint?: string | null;
  allocated_litres?: number | null;
  requested_litres?: number | null;
  proposed_runtime_s?: number | null;
  urgency_score?: number | null;
  urgency_status?: string | null;
  priority_rank?: number | null;
  [key: string]: unknown;
}

export interface AgentPlanRecord {
  plan_id?: string | null;
  status?: string | null;
  execution_status?: string | null;
  allocator_version?: string | null;
  pack?: string | null;
  generated_at?: number | null;
  constraints?: string[];
  consumers?: AgentPlanConsumer[];
  summary?: Record<string, number | null>;
  budget?: Record<string, unknown> | null;
  resource?: Record<string, unknown> | null;
  [key: string]: unknown;
}

export interface AgentSafetyEvaluation {
  cmd_id: string;
  node_id: string;
  requested_duration_s?: number | null;
  approved_duration_s?: number | null;
  safety_outcome: string;
  failed_rule_ids?: string[];
  reason_codes?: string[];
  warnings?: string[];
  evaluation_id?: string | null;
  control_allowed?: boolean;
  control_code?: string | null;
  control_detail?: string | null;
  dispatch_eligible?: boolean;
  rule_results?: Array<Record<string, unknown>>;
  [key: string]: unknown;
}

export interface AgentSafetyResult {
  status: string;
  plan_id?: string | null;
  reason?: string | null;
  gateway?: string;
  evaluations?: AgentSafetyEvaluation[];
  counts?: Record<string, number>;
  off_semantics?: string;
  [key: string]: unknown;
}

export interface AgentCommandOutcome {
  cmd_id: string;
  node_id: string;
  actuator?: string;
  command?: string;
  duration_s?: number | null;
  lifecycle_status: string;
  dispatched: boolean;
  confirmed_complete: boolean;
  acknowledged?: boolean;
  last_ack_state?: string | null;
  retry_count?: number;
  dispatch_attempts?: number;
  simulation_only?: boolean;
  execution_status?: string;
  safety_outcome?: string | null;
  safety_evaluation_id?: string | null;
  failure_reason?: string | null;
  blocked_class?: string | null;
  control_code?: string | null;
  source?: string;
  [key: string]: unknown;
}

export interface AgentExplanation {
  source: string;
  llm_enabled?: boolean;
  system: string;
  farms?: Array<Record<string, unknown>>;
  safety?: Array<Record<string, unknown>>;
  context?: Record<string, unknown>;
}

export interface AgentAdvicePayload {
  source?: string;
  items: Array<Record<string, unknown>>;
  note?: string;
}

export interface AgentDecisionRecord {
  cycle_id: string;
  trigger: string;
  status: string;
  started_at: number;
  observed_at?: number | null;
  executed_at?: number | null;
  finished_at?: number | null;
  duration_ms?: number | null;
  active_node?: string | null;
  mode?: string | null;
  provenance?: string;
  snapshot_ref?: string | null;
  world?: WorldSnapshot | null;
  resource?: Record<string, unknown>;
  forecast?: Record<string, unknown>;
  weather_intelligence?: Record<string, unknown>;
  weather_insights?: Array<Record<string, unknown>>;
  weather_adjustment?: Record<string, unknown>;
  policy?: Record<string, unknown>;
  urgency?: Record<string, unknown>;
  proposals?: AgentProposalRecord[];
  plan?: AgentPlanRecord | null;
  safety?: AgentSafetyResult | null;
  commands?: AgentCommandOutcome[];
  explanation?: AgentExplanation | null;
  advice?: AgentAdvicePayload | null;
  node_results?: AgentNodeResult[];
  errors?: AgentGraphError[];
  already_recorded?: boolean;
}

export interface AgentDecisionSummary {
  cycle_id: string | null;
  status: string | null;
  mode?: string | null;
  trigger?: string | null;
  provenance?: string | null;
  duration_ms?: number | null;
  observed_at?: number | null;
  started_at?: number | null;
  finished_at?: number | null;
  snapshot_ref?: string | null;
  plan_status?: string | null;
  plan_id?: string | null;
  allocated_count?: number;
  proposal_count?: number;
  unavailable_proposals?: number;
  safety_status?: string | null;
  safety_counts?: Record<string, number>;
  command_count?: number;
  system_explanation?: string | null;
  error_count?: number;
  created_at?: number | null;
}

export interface AgentDecisionListResponse {
  count: number;
  total: number;
  decisions: AgentDecisionSummary[];
}

export interface AgentGraphExecution {
  status: string;
  active_cycle_id: string | null;
  active_node: string | null;
}

export interface AgentGraphStatus {
  available: boolean;
  engine: string;
  graph_version: string;
  llm_enabled: boolean;
  nodes: string[];
  state_schema: string;
  execution: AgentGraphExecution;
  latest: AgentDecisionSummary | null;
  latest_record?: AgentDecisionSummary | null;
  counts: Record<string, number>;
  total: number;
  history_available: boolean;
  event: string;
  isolation: Record<string, unknown>;
}

export interface AgentDecisionEventData {
  cycle_id: string;
  status: string;
  active_node?: string | null;
  timestamp?: number;
  node?: string;
  node_status?: string;
  node_result?: AgentNodeResult;
  summary?: AgentDecisionSummary;
  [key: string]: unknown;
}

export interface AgentAdviceEventData {
  cycle_id: string;
  advice: AgentAdvicePayload;
  status?: string;
}
