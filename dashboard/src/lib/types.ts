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
