/** S-11 allocation preview fixtures shaped exactly like the API. Tests only. */

import type { AllocationEntry, AllocationPreview } from "@/lib/types";

import { NOW } from "./fixtures";

export function allocationEntry(overrides: Partial<AllocationEntry> = {}): AllocationEntry {
  return {
    node_id: "farm_a",
    priority_rank: 1,
    eligible: true,
    allocated: true,
    urgency_score: 0.8,
    urgency_status: "scored",
    current_moisture: 42.5,
    target_moisture: 60,
    critical_moisture: 25,
    pct_per_litre: 2,
    requested_litres: 8.75,
    allocated_litres: 5,
    flow_lps: 0.1,
    max_run_s: 60,
    max_delivery_l: 6,
    proposed_runtime_s: 50,
    limiting_constraint: "consumer_need",
    reason: "needed",
    detail: "Moisture is below target.",
    quality: "valid",
    provenance: "sim",
    execution_status: "NOT_EXECUTED",
    ...overrides,
  };
}

export function unavailablePreview(): AllocationPreview {
  return {
    plan_id: "alloc-test-unavailable",
    generated_at: NOW,
    status: "INSUFFICIENT_RESOURCE_DATA",
    execution_status: "NOT_EXECUTED",
    pack: "irrigation",
    allocator_version: "1.0.0",
    input_snapshot_at: NOW,
    policy: {},
    resource: {
      volume_l: null,
      available: false,
      source: null,
      reason: "NO_VALIDATED_VOLUME_MODEL",
      execution_status: "NOT_EXECUTED",
    },
    budget: {
      volume_l: null,
      reserve_floor_l: 5,
      available_l: null,
      allocated_l: 0,
      remaining_l: null,
      source: null,
      reason: "NO_VALIDATED_VOLUME_MODEL",
    },
    consumers: [
      allocationEntry({
        priority_rank: null,
        eligible: false,
        allocated: false,
        requested_litres: null,
        allocated_litres: 0,
        proposed_runtime_s: null,
        limiting_constraint: "eligibility",
        reason: "insufficient_urgency_data",
        detail: "NODE_OFFLINE",
      }),
    ],
    summary: {
      eligible_count: 0,
      ineligible_count: 1,
      allocated_count: 0,
      not_allocated_count: 1,
      total_available_l: null,
      total_allocated_l: 0,
      unallocated_l: null,
    },
    constraints: ["insufficient_resource_data"],
    rain_deferral_available: false,
    error: null,
    provenance: "sim",
  };
}

export function allocationPreview(): AllocationPreview {
  const entries: AllocationEntry[] = [
    allocationEntry(),
    allocationEntry({
      node_id: "farm_b",
      priority_rank: 2,
      urgency_score: 0.55,
      allocated_litres: 7,
      requested_litres: 12,
      limiting_constraint: "available_budget",
      reason: "critical",
      proposed_runtime_s: 70,
    }),
    allocationEntry({
      node_id: "farm_c",
      priority_rank: null,
      eligible: false,
      allocated: false,
      urgency_score: null,
      urgency_status: "reserved",
      current_moisture: null,
      requested_litres: null,
      allocated_litres: 0,
      proposed_runtime_s: null,
      limiting_constraint: "eligibility",
      reason: "reserved",
      detail: "Reserved slot is not deployed and is not scored.",
    }),
    allocationEntry({
      node_id: "farm_d",
      priority_rank: 3,
      eligible: true,
      allocated: false,
      urgency_score: 0.1,
      requested_litres: 0,
      allocated_litres: 0,
      proposed_runtime_s: null,
      limiting_constraint: "consumer_need",
      reason: "above_target",
      detail: "Moisture 65 % is at or above target 60 %.",
    }),
  ];
  return {
    ...unavailablePreview(),
    plan_id: "alloc-test-preview",
    status: "PREVIEW",
    budget: {
      volume_l: 20,
      reserve_floor_l: 5,
      available_l: 15,
      allocated_l: 12,
      remaining_l: 3,
      source: "fixture",
      reason: null,
    },
    consumers: entries,
    summary: {
      eligible_count: 3,
      ineligible_count: 1,
      allocated_count: 2,
      not_allocated_count: 2,
      total_available_l: 15,
      total_allocated_l: 12,
      unallocated_l: 3,
    },
    constraints: ["consumer_need", "available_budget", "reserved"],
  };
}
