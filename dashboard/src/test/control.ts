/** S-15 control-plane fixtures. Shaped like the control API. */

import type { ControlStatus } from "@/lib/types";

export function controlStatus(overrides: Partial<ControlStatus> = {}): ControlStatus {
  return {
    simulation_only: true,
    provenance: "SIMULATED",
    mode: {
      mode: "MANUAL",
      mode_valid: true,
      previous_mode: "AUTO",
      changed_at: 1_700_000_000,
      reason: "Operator changed the operating mode.",
      actor: "alice",
      source: "operator",
    },
    drought: {
      active: false,
      activated_at: null,
      activation_reason: null,
      activation_source: null,
      evidence: {},
      reserve_escalation_status: "NOT_ACTIVE",
      configuration_complete: false,
      normal_reserve_floor_l: 5,
      effective_reserve_floor_l: null,
      configured_drought_reserve_floor_l: null,
      critical_only: false,
      forecast_status: "NOT_IMPLEMENTED",
      operator_suppressed: false,
      deactivated_at: null,
      deactivation_reason: null,
      deactivation_actor: null,
    },
    kill_switch: {
      state: "off",
      active: false,
      commissioned: true,
      authoritative: true,
      event_id: null,
      activated_at: null,
      released_at: null,
      trigger_source: "startup_default",
      activation_reason: null,
      release_reason: null,
      release_actor: null,
      all_confirmed: true,
      stop_requests: [],
      source: "persistent_kill_switch_state",
    },
    pumps: [
      { node_id: "farm_a", actuator: "pump", pump_on: false, state_known: true, active_cmd_id: null, simulation_provider: true },
      { node_id: "farm_b", actuator: "pump", pump_on: false, state_known: true, active_cmd_id: null, simulation_provider: true },
    ],
    ...overrides,
  };
}

export function activeKillSwitch(overrides: Partial<ControlStatus> = {}): ControlStatus {
  const base = controlStatus();
  return controlStatus({
    kill_switch: {
      ...base.kill_switch,
      state: "on",
      active: true,
      event_id: "ks-test",
      activated_at: 1_700_000_100,
      all_confirmed: false,
      stop_requests: [
        {
          node_id: "farm_a",
          actuator: "pump",
          cmd_id: "off-a",
          request_id: "ks-test:farm_a:pump",
          status: "CONFIRMED_STOPPED",
          dispatched_at: 1_700_000_100,
          acknowledged_at: null,
          confirmed_at: 1_700_000_101,
          detail: "Simulator reports pump is off.",
          pump_on_at_check: false,
        },
        {
          node_id: "farm_b",
          actuator: "pump",
          cmd_id: "off-b",
          request_id: "ks-test:farm_b:pump",
          status: "DISPATCHED_UNCONFIRMED",
          dispatched_at: 1_700_000_100,
          acknowledged_at: null,
          confirmed_at: null,
          detail: "OFF dispatched, but no simulator pump state is available.",
          pump_on_at_check: null,
        },
      ],
    },
    ...overrides,
  });
}
