/**
 * Test fixtures shaped exactly like the real API responses captured in CP0.
 * They are used by tests only and are never imported by the application.
 */

import type { MeasurementSnapshot, NodeWithMetrics, WorldSnapshot } from "@/lib/types";

export const NOW = 1_797_060_000;

export function measurement(
  overrides: Partial<MeasurementSnapshot> & { metric: string },
): MeasurementSnapshot {
  return {
    value: 0,
    raw: 0,
    unit: "",
    received_at: NOW,
    age_seconds: 0,
    quality: "raw",
    calibrated: false,
    ...overrides,
  };
}

export function farm(overrides: Partial<NodeWithMetrics> = {}): NodeWithMetrics {
  return {
    node_id: "farm_a",
    node_type: "farm",
    deployment_status: "active",
    connection_state: "online",
    last_seen: NOW,
    seconds_since_last_seen: 0,
    uptime_s: 100,
    firmware_version: "1.0.0",
    ip: "192.168.101.5",
    rssi: -61,
    last_seq: 10,
    metric_count: 4,
    metrics: [
      measurement({ metric: "soil_raw", value: 2310, raw: 2310, unit: "adc" }),
      measurement({ metric: "soil_temp_c", value: 24.1, raw: 24.1, unit: "C" }),
      measurement({ metric: "air_temp_c", value: 27.3, raw: 27.3, unit: "C" }),
      measurement({ metric: "humidity_pct", value: 58, raw: 58, unit: "%" }),
    ],
    ...overrides,
  };
}

export function reservoir(overrides: Partial<NodeWithMetrics> = {}): NodeWithMetrics {
  return {
    node_id: "reservoir",
    node_type: "reservoir",
    deployment_status: "active",
    connection_state: "online",
    last_seen: NOW,
    seconds_since_last_seen: 0,
    uptime_s: 100,
    firmware_version: "1.0.0",
    ip: "192.168.101.5",
    rssi: -63,
    last_seq: 7,
    metric_count: 3,
    metrics: [
      measurement({ metric: "dist_cm", value: 42.8, raw: 42.8, unit: "cm" }),
      measurement({ metric: "lux", value: 15701, raw: 15701, unit: "lux" }),
      measurement({ metric: "rain_raw", value: 4018, raw: 4018, unit: "adc" }),
    ],
    ...overrides,
  };
}

export function reservedFarm(nodeId: string): NodeWithMetrics {
  return {
    node_id: nodeId,
    node_type: "farm",
    deployment_status: "reserved",
    connection_state: "unknown",
    last_seen: null,
    seconds_since_last_seen: null,
    uptime_s: null,
    firmware_version: null,
    ip: null,
    rssi: null,
    last_seq: null,
    metric_count: 0,
    metrics: [],
  };
}

export function worldSnapshot(overrides: Partial<WorldSnapshot> = {}): WorldSnapshot {
  return {
    project: "Samanvay",
    version: "0.1.0",
    timestamp: NOW,
    mode: "observe",
    active_pack: "irrigation",
    deployment: {
      farm_capacity: 4,
      active_farm_ids: ["farm_a", "farm_b"],
      reserved_farm_ids: ["farm_c", "farm_d"],
      reservoir_node_id: "reservoir",
    },
    mqtt: { connected: true, host: "127.0.0.1", port: 1883, error: null },
    database: { connected: true },
    farms: [
      farm(),
      farm({ node_id: "farm_b", last_seq: 8 }),
      reservedFarm("farm_c"),
      reservedFarm("farm_d"),
    ],
    reservoir: reservoir(),
    intelligence: {
      decision: { available: false, reason: "not_implemented" },
      forecast: { available: false, reason: "not_implemented" },
      urgency: { available: false, reason: "not_implemented" },
      alerts: { available: false, reason: "not_implemented" },
    },
    ...overrides,
  };
}
