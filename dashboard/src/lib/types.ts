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
}

export interface NodeSnapshot {
  node_id: string;
  node_type: NodeTypeName;
  deployment_status: DeploymentStatusName;
  connection_state: ConnectionStateName;
  last_seen: number | null;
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
}

export interface EventEnvelope {
  event_id: number;
  event: string;
  timestamp: number;
  data: unknown;
}

/** Events CP0 confirmed as implemented. Everything else is ignored. */
export const IMPLEMENTED_EVENTS = ["state_update", "reading", "node_status", "ack"] as const;

export type ImplementedEventName = (typeof IMPLEMENTED_EVENTS)[number];

export interface ReadingEventData {
  node_id: string;
  metric: string;
  value: number | null;
  unit: string;
  quality: string;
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
