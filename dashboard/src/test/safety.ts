/** S-14 safety fixtures. Shaped exactly like the read-only API. */

import type {
  AlertRecord,
  SafetyEvaluation,
  SafetyRuleResult,
  SafetyStatus,
} from "@/lib/types";

export function ruleResult(
  ruleId: string,
  status: SafetyRuleResult["status"],
  overrides: Partial<SafetyRuleResult> = {},
): SafetyRuleResult {
  const names: Record<string, string> = {
    S1: "Reservoir minimum level",
    S2: "Maximum pump runtime",
    S3: "Minimum soak interval",
    S4: "Maximum concurrent pumps",
    S5: "Soil-moisture saturation limit",
    S6: "Sensor data freshness and quality",
    S7: "Kill-switch state",
    S8: "Node connectivity and liveness",
  };
  return {
    rule_id: ruleId,
    rule_name: names[ruleId] ?? ruleId,
    status,
    reason_codes: status === "PASS" ? ["PASS_CODE"] : ["BLOCK_CODE"],
    warnings: [],
    evidence: { rule_id: ruleId, checked: true },
    ...overrides,
  };
}

export function safetyEvaluation(
  overrides: Partial<SafetyEvaluation> = {},
): SafetyEvaluation {
  const rules = ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"].map((id) =>
    ruleResult(id, id === "S2" ? "CLAMP" : "PASS"),
  );
  return {
    evaluation_id: "safe-001",
    command_id: "cmd-001",
    command_origin: "automatic",
    node_id: "farm_a",
    actuator: "pump",
    command: "on",
    requested_duration_s: 90,
    approved_duration_s: 60,
    outcome: "CLAMP",
    rule_results: rules,
    failed_rule_ids: [],
    warnings: ["RUNTIME_CLAMPED"],
    reason_codes: ["DURATION_CLAMPED"],
    evidence_snapshot: { request: { node_id: "farm_a", requested_duration_s: 90 } },
    pack_id: "irrigation",
    configuration_version: "sha256:test",
    pack_version: "sha256:test",
    safety_engine_version: "1.0.0",
    evaluated_at: 1_700_000_010,
    provenance: "SIMULATED",
    simulation_only: true,
    dispatch_outcome: "DISPATCHED_SIMULATED",
    previous_evaluation_id: null,
    ...overrides,
  };
}

export function blockedSafetyEvaluation(
  overrides: Partial<SafetyEvaluation> = {},
): SafetyEvaluation {
  const rules = ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"].map((id) =>
    id === "S1"
      ? ruleResult("S1", "BLOCK", {
          reason_codes: ["RESERVOIR_BELOW_MINIMUM"],
          evidence: { value: 8.5, threshold_pct: 15 },
        })
      : ruleResult(id, "PASS"),
  );
  return safetyEvaluation({
    evaluation_id: "safe-block-001",
    command_id: "cmd-blocked",
    outcome: "BLOCK",
    requested_duration_s: 30,
    approved_duration_s: null,
    rule_results: rules,
    failed_rule_ids: ["S1"],
    warnings: [],
    reason_codes: ["RESERVOIR_BELOW_MINIMUM"],
    dispatch_outcome: "BLOCKED",
    ...overrides,
  });
}

export function safetyStatus(overrides: Partial<SafetyStatus> = {}): SafetyStatus {
  return {
    available: true,
    safety_engine_version: "1.0.0",
    provenance: "SIMULATED",
    pack: "irrigation",
    pack_version: "sha256:test",
    configuration_valid: true,
    configuration_errors: [],
    configuration: {
      pack: "irrigation",
      pack_version: "sha256:test",
      source: "packs/irrigation.yaml",
      min_level_pct: 15,
      soak_min: 20,
      max_concurrent: 2,
      saturation_pct: 85,
      max_command_duration_s: 60,
      protocol_max_duration_s: 60,
      actuators: [
        { node_id: "farm_a", actuator_id: "pump_a", max_on_s: 60 },
        { node_id: "farm_b", actuator_id: "pump_b", max_on_s: 60 },
      ],
    },
    kill_switch: {
      state: "unknown",
      source: "no_authoritative_kill_switch_state",
      authoritative: false,
    },
    counts: { total: 3, allow: 1, clamp: 1, block: 1 },
    open_safety_alerts: { safety_reservoir_low: 1 },
    safety_alert_types: [
      "safety_reservoir_low",
      "safety_runtime_clamped",
      "safety_soak_interval",
      "safety_concurrency_limit",
      "safety_moisture_saturation",
      "safety_data_invalid",
      "safety_node_unavailable",
      "safety_configuration_invalid",
      "kill_switch_active",
      "safety_rule_triggered",
    ],
    deferred_to_s15: ["kill_switch_ui", "manual_override_ui"],
    ...overrides,
  };
}

export function safetyAlert(overrides: Partial<AlertRecord> = {}): AlertRecord {
  return {
    id: "alert-safety-1",
    type: "safety_reservoir_low",
    severity: "critical",
    status: "active",
    title: "Safety rule S1 blocked a command for farm_a",
    description: "Reservoir minimum level blocked a proposed ON command.",
    node_id: "farm_a",
    metric: null,
    dedupe_key: "safety:safety_reservoir_low:farm_a",
    created_at: 1_700_000_010,
    last_observed_at: 1_700_000_010,
    acknowledged_at: null,
    acknowledged_by: null,
    resolved_at: null,
    evidence: { rule_id: "S1", provenance: "simulated" },
    suggested_action: "Inspect the reservoir level.",
    source: "rule.safety.s1.v1",
    provenance: "simulated",
    ...overrides,
  };
}
