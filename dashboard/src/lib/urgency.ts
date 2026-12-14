import type { TranslationKey } from "@/i18n";

import type { UrgencyBandName, UrgencyNodeRecord } from "@/lib/types";

/** Display order of the four formula components. */
export const URGENCY_COMPONENTS = ["gap", "ttc", "sensitivity", "wait"] as const;

export type UrgencyComponentKey = (typeof URGENCY_COMPONENTS)[number];

const COMPONENT_KEYS: Record<UrgencyComponentKey, TranslationKey> = {
  gap: "urgency.component.gap",
  ttc: "urgency.component.ttc",
  sensitivity: "urgency.component.sensitivity",
  wait: "urgency.component.wait",
};

const BAND_KEYS: Record<UrgencyBandName, TranslationKey> = {
  low: "urgency.band.low",
  moderate: "urgency.band.moderate",
  high: "urgency.band.high",
  critical: "urgency.band.critical",
};

const REASON_KEYS: Record<string, TranslationKey> = {
  MOISTURE_UNCALIBRATED: "urgency.reason.MOISTURE_UNCALIBRATED",
  MOISTURE_STALE: "urgency.reason.MOISTURE_STALE",
  MOISTURE_INVALID: "urgency.reason.MOISTURE_INVALID",
  MOISTURE_MISSING: "urgency.reason.MOISTURE_MISSING",
  NODE_OFFLINE: "urgency.reason.NODE_OFFLINE",
  INSUFFICIENT_TREND_HISTORY: "urgency.reason.INSUFFICIENT_TREND_HISTORY",
  TTC_UNAVAILABLE: "urgency.reason.TTC_UNAVAILABLE",
  TTC_NOT_PROJECTED: "urgency.reason.TTC_NOT_PROJECTED",
  SENSITIVITY_NOT_CONFIGURED: "urgency.reason.SENSITIVITY_NOT_CONFIGURED",
  WATERING_HISTORY_UNAVAILABLE: "urgency.reason.WATERING_HISTORY_UNAVAILABLE",
  WATERING_TIMESTAMP_INVALID: "urgency.reason.WATERING_TIMESTAMP_INVALID",
  INVALID_POLICY_CONFIGURATION: "urgency.reason.INVALID_POLICY_CONFIGURATION",
  RAIN_PROBABILITY_UNAVAILABLE: "urgency.reason.RAIN_PROBABILITY_UNAVAILABLE",
  RESERVED: "urgency.reason.RESERVED",
};

export function componentLabelKey(key: string): TranslationKey {
  return COMPONENT_KEYS[key as UrgencyComponentKey] ?? "urgency.component.unknown";
}

export function bandLabelKey(band: string | null): TranslationKey {
  return band ? (BAND_KEYS[band as UrgencyBandName] ?? "urgency.band.none") : "urgency.band.none";
}

export function urgencyReasonKey(code: string): TranslationKey {
  return REASON_KEYS[code] ?? "urgency.reason.unknown";
}

/** Only valid scores are ranked. Unavailable and reserved nodes are excluded. */
export function rankedUrgency(nodes: UrgencyNodeRecord[]): UrgencyNodeRecord[] {
  return nodes
    .filter((node) => node.status === "scored" && node.score !== null)
    .sort((left, right) => (right.score ?? 0) - (left.score ?? 0));
}

export function urgencyForNode(
  nodes: UrgencyNodeRecord[],
  nodeId: string | null,
): UrgencyNodeRecord | null {
  if (!nodeId) {
    return null;
  }
  return nodes.find((node) => node.node_id === nodeId) ?? null;
}

export function formatScore(score: number | null): string {
  return score === null ? "—" : score.toFixed(2);
}
