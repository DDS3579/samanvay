import type {
  AckEventData,
  AgentAdviceEventData,
  AgentDecisionEventData,
  AlertEventData,
  AllocationEventData,
  CommandEventData,
  MeasurementSnapshot,
  NodeStatusEventData,
  NodeWithMetrics,
  ReadingEventData,
  SafetyEvaluation,
  UrgencyEventData,
  UrgencyNodeRecord,
  UrgencyPayload,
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

export function isReservoirForecast(value: unknown): value is import("@/lib/types").ReservoirForecast {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.reservoir_id === "string" &&
    typeof value.status === "string" &&
    typeof value.available === "boolean" &&
    typeof value.method === "string" &&
    typeof value.data_quality === "string" &&
    typeof value.confidence === "string" &&
    typeof value.volume_basis === "string" &&
    typeof value.last_update === "number" &&
    (value.current_level_pct === null || typeof value.current_level_pct === "number") &&
    (value.reserve_floor_pct === null || typeof value.reserve_floor_pct === "number") &&
    (value.net_depletion_rate_pp_per_hour === null ||
      typeof value.net_depletion_rate_pp_per_hour === "number") &&
    (value.time_to_floor_hours === null || typeof value.time_to_floor_hours === "number") &&
    (value.litres_per_hour === null || typeof value.litres_per_hour === "number")
  );
}

function isWeatherHourly(value: unknown): boolean {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.timestamp === "number" &&
    typeof value.time_local === "string" &&
    (value.temperature_c === null || typeof value.temperature_c === "number") &&
    (value.precipitation_probability_pct === null ||
      typeof value.precipitation_probability_pct === "number") &&
    (value.precipitation_mm === null || typeof value.precipitation_mm === "number")
  );
}

export function isWeatherData(value: unknown): value is import("@/lib/types").WeatherData {
  if (!isRecord(value)) {
    return false;
  }
  if (
    typeof value.provider !== "string" ||
    typeof value.status !== "string" ||
    typeof value.timezone !== "string" ||
    typeof value.coordinates !== "object" ||
    value.coordinates === null ||
    typeof value.location !== "object" ||
    value.location === null ||
    Array.isArray(value.hourly) === false ||
    !value.hourly.every(isWeatherHourly) ||
    typeof value.derived_rain_feature !== "object" ||
    value.derived_rain_feature === null
  ) {
    return false;
  }
  const feature = value.derived_rain_feature as Record<string, unknown>;
  return (
    typeof feature.available === "boolean" &&
    (feature.value === null || typeof feature.value === "number") &&
    typeof feature.unit === "string" &&
    typeof feature.method === "string" &&
    Array.isArray(feature.periods) &&
    feature.periods.every(isWeatherHourly)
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

function isUrgencyComponent(value: unknown): boolean {
  return (
    isRecord(value) &&
    isFiniteNumberOrNull(value.value) &&
    isFiniteNumberOrNull(value.weight) &&
    typeof value.available === "boolean" &&
    (typeof value.reason === "string" || value.reason === null)
  );
}

export function isUrgencyNode(value: unknown): value is UrgencyNodeRecord {
  if (!isRecord(value) || !isRecord(value.policy) || !isRecord(value.rain)) {
    return false;
  }
  const trend = value.trend;
  const watering = value.watering;
  const moisture = value.moisture;
  return (
    typeof value.node_id === "string" &&
    (value.deployment_status === "active" || value.deployment_status === "reserved") &&
    (value.status === "scored" ||
      value.status === "insufficient_data" ||
      value.status === "reserved") &&
    isFiniteNumberOrNull(value.score) &&
    (value.band === null ||
      value.band === "low" ||
      value.band === "moderate" ||
      value.band === "high" ||
      value.band === "critical") &&
    isRecord(value.components) &&
    Object.values(value.components).every(isUrgencyComponent) &&
    Array.isArray(value.reasons) &&
    value.reasons.every((reason) => typeof reason === "string") &&
    typeof value.policy.pack === "string" &&
    typeof value.policy.horizon_h === "number" &&
    (moisture === null ||
      (isRecord(moisture) &&
        isFiniteNumberOrNull(moisture.value) &&
        typeof moisture.unit === "string" &&
        typeof moisture.quality === "string" &&
        typeof moisture.calibrated === "boolean")) &&
    (trend === null ||
      (isRecord(trend) &&
        typeof trend.method === "string" &&
        typeof trend.available === "boolean" &&
        isFiniteNumberOrNull(trend.slope) &&
        isFiniteNumberOrNull(trend.ttc_hours) &&
        typeof trend.sample_count === "number")) &&
    (watering === null ||
      (isRecord(watering) &&
        typeof watering.completed_at === "number" &&
        typeof watering.hours_since === "number" &&
        typeof watering.evidence === "string")) &&
    typeof value.rain.available === "boolean" &&
    typeof value.rain.applied === "boolean" &&
    typeof value.provenance === "string" &&
    typeof value.generated_at === "number"
  );
}

export function isUrgencyPayload(value: unknown): value is UrgencyPayload {
  return (
    isRecord(value) &&
    typeof value.generated_at === "number" &&
    typeof value.active_pack === "string" &&
    typeof value.method === "string" &&
    typeof value.provenance === "string" &&
    typeof value.count === "number" &&
    typeof value.scored_count === "number" &&
    Array.isArray(value.nodes) &&
    value.nodes.every(isUrgencyNode)
  );
}

export function isUrgencyEvent(value: unknown): value is UrgencyEventData {
  return (
    isRecord(value) &&
    typeof value.generated_at === "number" &&
    typeof value.active_pack === "string" &&
    typeof value.method === "string" &&
    typeof value.provenance === "string" &&
    typeof value.count === "number" &&
    typeof value.scored_count === "number" &&
    Array.isArray(value.nodes) &&
    value.nodes.every(isUrgencyNode)
  );
}

export function isAllocationPreview(value: unknown): value is AllocationEventData {
  if (!isRecord(value) || !Array.isArray(value.consumers)) {
    return false;
  }
  const budget = value.budget;
  return (
    (typeof value.plan_id === "string" || value.plan_id === null) &&
    typeof value.generated_at === "number" &&
    typeof value.status === "string" &&
    typeof value.execution_status === "string" &&
    typeof value.pack === "string" &&
    (budget === null ||
      (isRecord(budget) &&
        isFiniteNumberOrNull(budget.available_l) &&
        typeof budget.allocated_l === "number" &&
        isFiniteNumberOrNull(budget.remaining_l))) &&
    value.consumers.every(
      (entry) =>
        isRecord(entry) &&
        typeof entry.node_id === "string" &&
        typeof entry.reason === "string" &&
        typeof entry.allocated_litres === "number" &&
        typeof entry.allocated === "boolean",
    )
  );
}

export function isCommandRecord(value: unknown): value is CommandEventData {
  return (
    isRecord(value) &&
    typeof value.cmd_id === "string" &&
    typeof value.node_id === "string" &&
    typeof value.actuator === "string" &&
    (value.command === "on" || value.command === "off") &&
    (value.duration_s === null ||
      (typeof value.duration_s === "number" && Number.isFinite(value.duration_s))) &&
    typeof value.lifecycle_status === "string" &&
    typeof value.dispatch_mode === "string" &&
    typeof value.retry_count === "number" &&
    typeof value.dispatch_attempts === "number" &&
    typeof value.provenance === "string" &&
    typeof value.simulation_only === "boolean"
  );
}

export function isSafetyEvaluation(value: unknown): value is SafetyEvaluation {
  if (!isRecord(value) || !Array.isArray(value.rule_results)) {
    return false;
  }
  return (
    typeof value.evaluation_id === "string" &&
    (typeof value.command_id === "string" || value.command_id === null) &&
    typeof value.node_id === "string" &&
    (value.command === "on" || value.command === "off") &&
    (value.outcome === "ALLOW" || value.outcome === "CLAMP" || value.outcome === "BLOCK") &&
    typeof value.evaluated_at === "number" &&
    typeof value.provenance === "string" &&
    typeof value.safety_engine_version === "string" &&
    value.rule_results.every(
      (rule) =>
        isRecord(rule) &&
        typeof rule.rule_id === "string" &&
        typeof rule.status === "string",
    )
  );
}

export function isBenchResultsResponse(
  value: unknown,
): value is import("@/lib/types").BenchResultsResponse {
  if (!isRecord(value)) return false;
  if (value.experiment_id !== null && typeof value.experiment_id !== "string") return false;
  if (typeof value.status !== "string") return false;
  if (!Array.isArray(value.runs)) return false;
  const runsValid = value.runs.every(
    (run) =>
      isRecord(run) &&
      typeof run.scenario === "string" &&
      typeof run.policy === "string" &&
      typeof run.seed === "number" &&
      typeof run.status === "string",
  );
  if (!runsValid) return false;
  if (!isRecord(value.aggregates)) return false;
  return (
    Array.isArray(value.aggregates.by_scenario_policy) &&
    Array.isArray(value.aggregates.overall) &&
    typeof value.run_count === "number"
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

export function isAgentDecisionEvent(value: unknown): value is AgentDecisionEventData {
  if (!isRecord(value)) return false;
  if (typeof value.cycle_id !== "string" || value.cycle_id.length === 0) return false;
  if (typeof value.status !== "string") return false;
  if (!["running", "completed", "partial", "failed", "busy"].includes(value.status)) {
    return false;
  }
  if (value.status === "running") {
    return (
      value.active_node === undefined ||
      value.active_node === null ||
      typeof value.active_node === "string"
    );
  }
  if (value.world !== undefined && value.world !== null && !isRecord(value.world)) {
    return false;
  }
  return true;
}

export function isAgentAdviceEvent(value: unknown): value is AgentAdviceEventData {
  if (!isRecord(value)) return false;
  if (typeof value.cycle_id !== "string" || value.cycle_id.length === 0) return false;
  if (!isRecord(value.advice)) return false;
  return Array.isArray(value.advice.items);
}
