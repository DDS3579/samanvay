/** S-12 command fixtures. Shaped exactly like the read-only API. */

import type { ActuationStatus, CommandRecord } from "@/lib/types";

export function commandRecord(overrides: Partial<CommandRecord> = {}): CommandRecord {
  return {
    cmd_id: "cmd-001",
    node_id: "farm_a",
    actuator: "pump",
    command: "on",
    duration_s: 10,
    allocation_plan_id: "alloc-1",
    created_at: 1_700_000_000,
    lifecycle_status: "STARTED",
    last_ack_state: "started",
    last_ack_at: 1_700_000_002,
    dispatch_mode: "simulation",
    dispatch_attempts: 1,
    retry_count: 0,
    last_dispatch_at: 1_700_000_001,
    started_at: 1_700_000_002,
    completed_at: null,
    completion_deadline: 1_700_000_022,
    failure_reason: null,
    safety_evaluation_id: null,
    safety_outcome: null,
    provenance: "simulation",
    execution_status: "SIMULATED",
    simulation_only: true,
    ...overrides,
  };
}

export function timedOutCommand(): CommandRecord {
  return commandRecord({
    cmd_id: "cmd-002",
    node_id: "farm_b",
    lifecycle_status: "COMPLETION_TIMEOUT",
    last_ack_state: "started",
    completed_at: null,
    retry_count: 1,
    failure_reason: "No done acknowledgement before the completion deadline.",
  });
}

export const actuationStatus: ActuationStatus = {
  simulation_only: true,
  dispatch_mode: "simulation",
  transport: "recording",
  transport_simulated: true,
  in_flight: 1,
  counts: {
    CREATED: 0,
    SIMULATED_DISPATCHED: 0,
    RECEIVED: 0,
    STARTED: 1,
    DONE: 0,
    REJECTED: 0,
    DEVICE_EXPIRED: 0,
    START_TIMEOUT: 0,
    COMPLETION_TIMEOUT: 1,
    CANCELLED: 0,
  },
  ack_window_s: 5,
  completion_grace_s: 10,
  max_retries: 1,
};
