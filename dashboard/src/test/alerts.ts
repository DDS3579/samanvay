import type { AlertRecord } from "@/lib/types";

export function alertRecord(overrides: Partial<AlertRecord> = {}): AlertRecord {
  return {
    id: "alert-1",
    type: "stale_data",
    severity: "warning",
    status: "active",
    title: "STALE DATA on farm_a",
    description: "No telemetry for 90 s.",
    node_id: "farm_a",
    metric: null,
    dedupe_key: "stale_data:farm_a",
    created_at: 1000,
    last_observed_at: 1090,
    acknowledged_at: null,
    acknowledged_by: null,
    resolved_at: null,
    evidence: { last_received_at: 1000, age_seconds: 90 },
    suggested_action: "Inspect the node connection and telemetry stream.",
    source: "stale_data",
    provenance: "measured",
    ...overrides,
  };
}
