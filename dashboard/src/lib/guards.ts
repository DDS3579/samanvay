import type {
  AckEventData,
  AlertEventData,
  MeasurementSnapshot,
  NodeStatusEventData,
  NodeWithMetrics,
  ReadingEventData,
  WorldSnapshot,
} from "@/lib/types";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isFiniteNumberOrNull(value: unknown): value is number | null {
  return value === null || (typeof value === "number" && Number.isFinite(value));
}

function isMeasurement(value: unknown): value is MeasurementSnapshot {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.metric === "string" &&
    (typeof value.value === "number" && Number.isFinite(value.value) || value.value === null) &&
    isFiniteNumberOrNull(value.raw) &&
    typeof value.unit === "string" &&
    isFiniteNumberOrNull(value.received_at) &&
    isFiniteNumberOrNull(value.age_seconds) &&
    typeof value.quality === "string" &&
    typeof value.calibrated === "boolean"
  );
}

function isNodeWithMetrics(value: unknown): value is NodeWithMetrics {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.node_id === "string" &&
    (value.node_type === "farm" || value.node_type === "reservoir") &&
    (value.deployment_status === "active" || value.deployment_status === "reserved") &&
    (value.connection_state === "online" ||
      value.connection_state === "offline" ||
      value.connection_state === "unknown") &&
    isFiniteNumberOrNull(value.last_seen) &&
    isFiniteNumberOrNull(value.seconds_since_last_seen) &&
    isFiniteNumberOrNull(value.uptime_s) &&
    (typeof value.firmware_version === "string" || value.firmware_version === null) &&
    (typeof value.ip === "string" || value.ip === null) &&
    isFiniteNumberOrNull(value.rssi) &&
    (typeof value.last_seq === "number" || value.last_seq === null) &&
    typeof value.metric_count === "number" &&
    Number.isInteger(value.metric_count) &&
    Array.isArray(value.metrics) &&
    value.metrics.every(isMeasurement)
  );
}

function isFeatureAvailability(value: unknown): boolean {
  return (
    isRecord(value) &&
    typeof value.available === "boolean" &&
    (typeof value.reason === "string" || value.reason === null)
  );
}

export function isWorldSnapshot(value: unknown): value is WorldSnapshot {
  if (!isRecord(value) || !isRecord(value.deployment) || !isRecord(value.intelligence)) {
    return false;
  }
  const deployment = value.deployment;
  const intelligence = value.intelligence;
  const mqtt = value.mqtt;
  const database = value.database;

  return (
    typeof value.project === "string" &&
    typeof value.version === "string" &&
    typeof value.timestamp === "number" &&
    Number.isFinite(value.timestamp) &&
    typeof value.mode === "string" &&
    typeof value.active_pack === "string" &&
    typeof deployment.farm_capacity === "number" &&
    Array.isArray(deployment.active_farm_ids) &&
    deployment.active_farm_ids.every((id) => typeof id === "string") &&
    Array.isArray(deployment.reserved_farm_ids) &&
    deployment.reserved_farm_ids.every((id) => typeof id === "string") &&
    typeof deployment.reservoir_node_id === "string" &&
    isRecord(mqtt) &&
    typeof mqtt.connected === "boolean" &&
    (typeof mqtt.host === "string" || mqtt.host === null) &&
    isFiniteNumberOrNull(mqtt.port) &&
    (typeof mqtt.error === "string" || mqtt.error === null) &&
    isRecord(database) &&
    typeof database.connected === "boolean" &&
    Array.isArray(value.farms) &&
    value.farms.every(isNodeWithMetrics) &&
    (value.reservoir === null || isNodeWithMetrics(value.reservoir)) &&
    isFeatureAvailability(intelligence.decision) &&
    isFeatureAvailability(intelligence.forecast) &&
    isFeatureAvailability(intelligence.urgency) &&
    isFeatureAvailability(intelligence.alerts)
  );
}

export function isReadingEvent(value: unknown): value is ReadingEventData {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.node_id === "string" &&
    typeof value.metric === "string" &&
    (typeof value.value === "number" && Number.isFinite(value.value) || value.value === null) &&
    typeof value.unit === "string" &&
    typeof value.quality === "string"
  );
}

export function isAlertEvent(value: unknown): value is AlertEventData {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.id === "string" &&
    typeof value.type === "string" &&
    (value.severity === "critical" || value.severity === "warning" || value.severity === "info") &&
    (value.status === "active" ||
      value.status === "acknowledged" ||
      value.status === "resolved") &&
    typeof value.title === "string" &&
    typeof value.description === "string" &&
    (typeof value.node_id === "string" || value.node_id === null) &&
    (typeof value.metric === "string" || value.metric === null) &&
    isFiniteNumberOrNull(value.created_at) &&
    isFiniteNumberOrNull(value.last_observed_at) &&
    (typeof value.suggested_action === "string" || value.suggested_action === undefined)
  );
}

export function isNodeStatusEvent(value: unknown): value is NodeStatusEventData {
  return (
    isRecord(value) &&
    typeof value.node_id === "string" &&
    (value.state === "online" || value.state === "offline") &&
    typeof value.last_seen === "number" &&
    Number.isFinite(value.last_seen)
  );
}

export function isAckEvent(value: unknown): value is AckEventData {
  return (
    isRecord(value) &&
    typeof value.cmd_id === "string" &&
    typeof value.node_id === "string" &&
    (value.state === "received" ||
      value.state === "started" ||
      value.state === "done" ||
      value.state === "rejected" ||
      value.state === "expired") &&
    typeof value.pump_on === "boolean" &&
    (value.reason === undefined || typeof value.reason === "string" || value.reason === null)
  );
}
