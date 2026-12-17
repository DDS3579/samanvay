/** Translation-key helpers for backend alert types. Unknown types stay labelled. */

import type { TranslationKey } from "@/i18n";

const TYPE_KEYS: Record<string, TranslationKey> = {
  node_offline: "alerts.type.node_offline",
  stale_data: "alerts.type.stale_data",
  stuck_sensor: "alerts.type.stuck_sensor",
  low_reservoir: "alerts.type.low_reservoir",
  sensor_fault: "alerts.type.sensor_fault",
  kill_switch_active: "alerts.type.kill_switch_active",
  drought_mode_activated: "alerts.type.drought_mode_activated",
  drought_mode_deactivated: "alerts.type.drought_mode_deactivated",
  drought_configuration_incomplete: "alerts.type.drought_configuration_incomplete",
  kill_switch_stop_unconfirmed: "alerts.type.kill_switch_stop_unconfirmed",
  safety_rule_triggered: "alerts.type.safety_rule_triggered",
  safety_reservoir_low: "alerts.type.safety_reservoir_low",
  safety_runtime_clamped: "alerts.type.safety_runtime_clamped",
  safety_soak_interval: "alerts.type.safety_soak_interval",
  safety_concurrency_limit: "alerts.type.safety_concurrency_limit",
  safety_moisture_saturation: "alerts.type.safety_moisture_saturation",
  safety_data_invalid: "alerts.type.safety_data_invalid",
  safety_node_unavailable: "alerts.type.safety_node_unavailable",
  safety_configuration_invalid: "alerts.type.safety_configuration_invalid",
};

export function alertTypeKey(type: string): TranslationKey {
  return TYPE_KEYS[type] ?? "alerts.type.unknown";
}

export const ALERT_STATUS_KEYS = {
  active: "alerts.status.active",
  acknowledged: "alerts.status.acknowledged",
  resolved: "alerts.status.resolved",
} as const;
