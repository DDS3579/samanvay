/** Translation-key helpers for backend alert types. Unknown types stay labelled. */

import type { TranslationKey } from "@/i18n";

const TYPE_KEYS: Record<string, TranslationKey> = {
  node_offline: "alerts.type.node_offline",
  stale_data: "alerts.type.stale_data",
  stuck_sensor: "alerts.type.stuck_sensor",
  low_reservoir: "alerts.type.low_reservoir",
  sensor_fault: "alerts.type.sensor_fault",
  kill_switch_active: "alerts.type.kill_switch_active",
  safety_rule_triggered: "alerts.type.safety_rule_triggered",
};

export function alertTypeKey(type: string): TranslationKey {
  return TYPE_KEYS[type] ?? "alerts.type.unknown";
}

export const ALERT_STATUS_KEYS = {
  active: "alerts.status.active",
  acknowledged: "alerts.status.acknowledged",
  resolved: "alerts.status.resolved",
} as const;
