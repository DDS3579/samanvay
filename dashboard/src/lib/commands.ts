/** Command lifecycle display helpers (S-12). Presentation only. */

import type { TranslationKey } from "@/i18n";
import type { CommandLifecycleName, CommandRecord } from "@/lib/types";

export const SIMULATION_LABEL: TranslationKey = "command.simulation_badge";

export const LIFECYCLE_ORDER: CommandLifecycleName[] = [
  "CREATED",
  "SIMULATED_DISPATCHED",
  "RECEIVED",
  "STARTED",
  "DONE",
];

export const IN_FLIGHT: CommandLifecycleName[] = [
  "CREATED",
  "SIMULATED_DISPATCHED",
  "RECEIVED",
  "STARTED",
];

const LIFECYCLE_KEYS: Record<CommandLifecycleName, TranslationKey> = {
  CREATED: "command.lifecycle.CREATED",
  SIMULATED_DISPATCHED: "command.lifecycle.SIMULATED_DISPATCHED",
  RECEIVED: "command.lifecycle.RECEIVED",
  STARTED: "command.lifecycle.STARTED",
  DONE: "command.lifecycle.DONE",
  REJECTED: "command.lifecycle.REJECTED",
  DEVICE_EXPIRED: "command.lifecycle.DEVICE_EXPIRED",
  START_TIMEOUT: "command.lifecycle.START_TIMEOUT",
  COMPLETION_TIMEOUT: "command.lifecycle.COMPLETION_TIMEOUT",
  CANCELLED: "command.lifecycle.CANCELLED",
};

export function lifecycleKey(status: string): TranslationKey {
  return LIFECYCLE_KEYS[status as CommandLifecycleName] ?? "command.lifecycle.unknown";
}

const ACK_KEYS: Record<string, TranslationKey> = {
  received: "command.ack.received",
  started: "command.ack.started",
  done: "command.ack.done",
  rejected: "command.ack.rejected",
  expired: "command.ack.expired",
};

export function ackKey(state: string): TranslationKey {
  return ACK_KEYS[state] ?? "command.none";
}

export function isTerminal(status: string): boolean {
  return !IN_FLIGHT.includes(status as CommandLifecycleName);
}

export interface TimelineStep {
  key: string;
  at: number | null;
  done: boolean;
}

/** Only events with a stored timestamp appear. Nothing is invented. */
export function commandTimeline(command: CommandRecord): TimelineStep[] {
  const started = command.started_at;
  return [
    { key: "CREATED", at: command.created_at, done: command.created_at !== null },
    {
      key: "SIMULATED_DISPATCHED",
      at: command.last_dispatch_at,
      done: command.last_dispatch_at !== null,
    },
    {
      key: "RECEIVED",
      at: command.last_ack_state === "received" ? command.last_ack_at : null,
      done: command.last_ack_state === "received" || command.last_ack_state === "started"
        || command.last_ack_state === "done",
    },
    { key: "STARTED", at: started, done: started !== null },
    {
      key: "DONE",
      at: command.completed_at,
      done: command.lifecycle_status === "DONE" && command.completed_at !== null,
    },
  ];
}

export function simulationOnly(command: CommandRecord): boolean {
  return command.simulation_only && command.provenance === "simulation";
}
