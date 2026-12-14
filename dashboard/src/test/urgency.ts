/** S-10 urgency fixtures shaped exactly like GET /api/urgency. Tests only. */

import type { UrgencyNodeRecord, UrgencyPayload } from "@/lib/types";

import { NOW } from "./fixtures";

export function urgencyNode(overrides: Partial<UrgencyNodeRecord> = {}): UrgencyNodeRecord {
  return {
    node_id: "farm_a",
    node_type: "farm",
    deployment_status: "active",
    status: "scored",
    score: 0.58,
    band: "moderate",
    components: {
      gap: { value: 0.5, weight: 0.4, available: true, reason: null },
      ttc: { value: 0.76, weight: 0.3, available: true, reason: null },
      sensitivity: { value: 0.5, weight: 0.2, available: true, reason: null },
      wait: { value: 0.5, weight: 0.1, available: true, reason: null },
    },
    reasons: [],
    policy: {
      pack: "irrigation",
      target: 60,
      critical: 25,
      wilt: 25,
      sensitivity: 0.5,
      horizon_h: 12,
      weights: { gap: 0.4, ttc: 0.3, sens: 0.2, wait: 0.1 },
      bands: { low: 0.4, moderate: 0.7, high: 0.9 },
    },
    moisture: {
      value: 42.5,
      unit: "%",
      quality: "valid",
      calibrated: true,
      received_at: NOW,
      calibration_id: "cal-farm_a-soil_moisture-v1",
      calibration_version: 1,
    },
    trend: {
      method: "linear_30m_fallback",
      window_s: 1800,
      available: true,
      reason: null,
      ttc_reason: null,
      sample_count: 3,
      observation_start: NOW - 1800,
      observation_end: NOW,
      slope: -6,
      slope_unit: "percentage_points_per_hour",
      ttc_hours: 2.9,
    },
    watering: {
      available: true,
      completed_at: NOW - 43_200,
      hours_since: 12,
      evidence: "command_ack_done",
      command_id: "c-1",
    },
    rain: {
      available: false,
      applied: false,
      reason: "RAIN_PROBABILITY_UNAVAILABLE",
      probability_pct: null,
      source: null,
      observed_at: null,
      discount: null,
      probability_condition_met: null,
      moisture_condition_met: null,
      score_before: 0.58,
      score_after: 0.58,
    },
    provenance: "sim",
    generated_at: NOW,
    ...overrides,
  };
}

export function insufficientNode(overrides: Partial<UrgencyNodeRecord> = {}): UrgencyNodeRecord {
  return urgencyNode({
    node_id: "farm_b",
    status: "insufficient_data",
    score: null,
    band: null,
    components: {
      gap: { value: null, weight: 0.4, available: false, reason: "MOISTURE_MISSING" },
      ttc: { value: null, weight: 0.3, available: false, reason: null },
      sensitivity: { value: null, weight: 0.2, available: false, reason: null },
      wait: { value: null, weight: 0.1, available: false, reason: null },
    },
    reasons: ["MOISTURE_MISSING", "WATERING_HISTORY_UNAVAILABLE"],
    moisture: {
      value: null,
      unit: "%",
      quality: "missing",
      calibrated: false,
      received_at: null,
      calibration_id: null,
      calibration_version: null,
    },
    trend: null,
    watering: null,
    rain: {
      available: false,
      applied: false,
      reason: "RAIN_PROBABILITY_UNAVAILABLE",
      probability_pct: null,
      source: null,
      observed_at: null,
      discount: null,
      probability_condition_met: null,
      moisture_condition_met: null,
      score_before: null,
      score_after: null,
    },
    ...overrides,
  });
}

export function reservedNode(nodeId: string): UrgencyNodeRecord {
  return urgencyNode({
    node_id: nodeId,
    deployment_status: "reserved",
    status: "reserved",
    score: null,
    band: null,
    components: {},
    reasons: ["RESERVED"],
    moisture: null,
    trend: null,
    watering: null,
  });
}

export function urgencyPayload(nodes: UrgencyNodeRecord[]): UrgencyPayload {
  return {
    generated_at: NOW,
    active_pack: "irrigation",
    method: "linear_30m_fallback",
    provenance: "sim",
    policy: {},
    count: nodes.length,
    scored_count: nodes.filter((node) => node.status === "scored").length,
    nodes,
  };
}
