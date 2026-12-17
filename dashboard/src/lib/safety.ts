/** S-14 safety presentation helpers. Read-only labels and plain-language reasons. */

import type { TranslationKey } from "@/i18n";
import type { SafetyEvaluation } from "@/lib/types";

export const SAFETY_OUTCOME_KEYS: Record<string, TranslationKey> = {
  ALLOW: "safety.outcome.ALLOW",
  CLAMP: "safety.outcome.CLAMP",
  BLOCK: "safety.outcome.BLOCK",
};

export function safetyOutcomeKey(outcome: string | null | undefined): TranslationKey {
  return SAFETY_OUTCOME_KEYS[outcome ?? ""] ?? "safety.outcome.BLOCK";
}

export function ruleStatusKey(status: string): TranslationKey {
  const known = ["PASS", "WARN", "CLAMP", "BLOCK", "NOT_APPLICABLE", "UNKNOWN"];
  return known.includes(status)
    ? (`safety.rule_status.${status}` as TranslationKey)
    : "safety.rule_status.UNKNOWN";
}

export function ruleNameKey(ruleId: string): TranslationKey {
  const known = ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8"];
  return known.includes(ruleId)
    ? (`safety.rule.${ruleId}` as TranslationKey)
    : "safety.rules";
}

export function killSwitchKey(state: string | null | undefined): TranslationKey {
  if (state === "off") {
    return "safety.kill_switch_state.off";
  }
  if (state === "on") {
    return "safety.kill_switch_state.on";
  }
  return "safety.kill_switch_state.unknown";
}

export function dispatchOutcomeKey(outcome: string | null | undefined): TranslationKey {
  const known = [
    "BLOCKED",
    "AUTHORIZED",
    "DISPATCHED_SIMULATED",
    "DISPATCHED_SIMULATED_RETRY",
    "DISPATCH_FAILED",
    "PENDING",
  ];
  return known.includes(outcome ?? "")
    ? (`safety.dispatch.${outcome}` as TranslationKey)
    : "safety.dispatch.PENDING";
}

/**
 * Plain-language blocked reason for the Farms page. Internal rule codes stay in
 * the Control audit detail. Order follows safety importance, not log order.
 */
export function plainBlockedReason(evaluation: SafetyEvaluation): TranslationKey {
  const failed = new Set(evaluation.failed_rule_ids);
  const reasons = new Set(evaluation.reason_codes);
  if (
    reasons.has("SAFETY_CONFIGURATION_INVALID") ||
    reasons.has("ACTUATOR_CONFIG_INVALID")
  ) {
    return "safety.simple.configuration";
  }
  if (failed.has("S7")) {
    return "safety.simple.kill_switch";
  }
  if (failed.has("S1")) {
    return "safety.simple.reservoir_low";
  }
  if (failed.has("S5")) {
    return "safety.simple.moisture_saturation";
  }
  if (failed.has("S3")) {
    return "safety.simple.soak";
  }
  if (failed.has("S4")) {
    return "safety.simple.concurrency";
  }
  if (failed.has("S8")) {
    return "safety.simple.node_unavailable";
  }
  if (failed.has("S6")) {
    return "safety.simple.data_invalid";
  }
  if (failed.has("S2")) {
    return "safety.simple.runtime_invalid";
  }
  return "safety.simple.generic";
}

export function formatSafetyClock(epoch: number | null | undefined): string {
  if (epoch === null || epoch === undefined) {
    return "—";
  }
  return `${new Date(epoch * 1000).toISOString().slice(11, 19)}Z`;
}
