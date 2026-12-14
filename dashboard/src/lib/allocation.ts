import type { TranslationKey } from "@/i18n";

import type { AllocationEntry } from "@/lib/types";

const REASON_KEYS: Record<string, TranslationKey> = {
  critical: "allocation.reason.critical",
  needed: "allocation.reason.needed",
  rain_wait: "allocation.reason.rain_wait",
  no_budget: "allocation.reason.no_budget",
  stale_data: "allocation.reason.stale_data",
  above_target: "allocation.reason.above_target",
  below_minimum_dose: "allocation.reason.below_minimum_dose",
  concurrency_limit: "allocation.reason.concurrency_limit",
  missing_conversion_calibration: "allocation.reason.missing_conversion_calibration",
  actuator_unavailable: "allocation.reason.actuator_unavailable",
  insufficient_urgency_data: "allocation.reason.insufficient_urgency_data",
  invalid_configuration: "allocation.reason.invalid_configuration",
  reserved: "allocation.reason.reserved",
  insufficient_resource_data: "allocation.reason.insufficient_resource_data",
  consumer_disabled: "allocation.reason.consumer_disabled",
};

const CONSTRAINT_KEYS: Record<string, TranslationKey> = {
  consumer_need: "allocation.constraint.consumer_need",
  available_budget: "allocation.constraint.available_budget",
  actuator_max_delivery: "allocation.constraint.actuator_max_delivery",
  minimum_dose: "allocation.constraint.minimum_dose",
  concurrency_limit: "allocation.constraint.concurrency_limit",
  resource_volume_unavailable: "allocation.constraint.resource_volume_unavailable",
  eligibility: "allocation.constraint.eligibility",
};

const STATUS_KEYS: Record<string, TranslationKey> = {
  PREVIEW: "allocation.status.PREVIEW",
  INSUFFICIENT_RESOURCE_DATA: "allocation.status.INSUFFICIENT_RESOURCE_DATA",
  INVALID_CONFIGURATION: "allocation.status.INVALID_CONFIGURATION",
  NOT_CALCULATED: "allocation.status.NOT_CALCULATED",
};

export function allocationReasonKey(reason: string): TranslationKey {
  return REASON_KEYS[reason] ?? "allocation.reason.unknown";
}

export function allocationConstraintKey(constraint: string | null): TranslationKey | null {
  if (!constraint) {
    return null;
  }
  return CONSTRAINT_KEYS[constraint] ?? "allocation.constraint.unknown";
}

export function allocationStatusKey(status: string): TranslationKey {
  return STATUS_KEYS[status] ?? "allocation.status.unknown";
}

export function formatLitres(value: number | null | undefined): string {
  return value === null || value === undefined || !Number.isFinite(value)
    ? "—"
    : value.toFixed(2);
}

export function formatSeconds(value: number | null | undefined): string {
  return value === null || value === undefined || !Number.isFinite(value)
    ? "—"
    : value.toFixed(1);
}

/** Priority order: valid ranks first, then node ID. */
export function sortedAllocationEntries(entries: AllocationEntry[]): AllocationEntry[] {
  return [...entries].sort((left, right) => {
    const leftRank = left.priority_rank ?? Number.MAX_SAFE_INTEGER;
    const rightRank = right.priority_rank ?? Number.MAX_SAFE_INTEGER;
    return leftRank - rightRank || left.node_id.localeCompare(right.node_id);
  });
}
