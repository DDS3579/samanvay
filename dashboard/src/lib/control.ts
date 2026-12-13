/**
 * Control rules for CP3.
 *
 * The backend of this build serves only GET /api/health, /api/state,
 * /api/nodes and /api/readings, plus the read-only /ws stream. It has no pump
 * command endpoint, no mode-change endpoint and no kill-switch endpoint.
 *
 * This module records that fact once. Controls read it, so a control can never
 * be enabled for an endpoint that does not exist.
 */

import type { TranslationKey } from "@/i18n";
import type { AckEventData } from "@/lib/types";

/** Hold time for pump activation. Both pointer and keyboard use this value. */
export const HOLD_MS = 1200;

/** Duration bounds. The backend exposes no pack limit, so these are deliberate. */
export const DURATION_MIN_S = 5;
export const DURATION_MAX_S = 300;
export const DURATION_DEFAULT_S = 30;
export const DURATION_SOURCE_NOTE: TranslationKey = "control.pump.duration_hint";

export interface CapabilityStatus {
  /** True only when the endpoint exists and is verified. */
  available: boolean;
  /** The HTTP path, or null when no endpoint exists. */
  endpoint: string | null;
  reasonKey: TranslationKey;
}

export interface ControlCapabilities {
  pumpCommand: CapabilityStatus;
  modeChange: CapabilityStatus;
  killSwitch: CapabilityStatus;
  calibration: CapabilityStatus;
  recommendationAuthority: CapabilityStatus;
}

export const CAPABILITIES: ControlCapabilities = {
  pumpCommand: {
    available: false,
    endpoint: null,
    reasonKey: "control.pump.unavailable",
  },
  modeChange: {
    available: false,
    endpoint: null,
    reasonKey: "control.autonomy.mode_readonly",
  },
  killSwitch: {
    available: false,
    endpoint: null,
    reasonKey: "emergency.disabled",
  },
  calibration: {
    available: false,
    endpoint: null,
    reasonKey: "readiness.detail.calibration_none",
  },
  recommendationAuthority: {
    available: false,
    endpoint: null,
    reasonKey: "control.autonomy.authority_unknown",
  },
};

export function isControlAvailable(capability: CapabilityStatus): boolean {
  return capability.available && capability.endpoint !== null;
}

export function pumpCommandAvailable(): boolean {
  return isControlAvailable(CAPABILITIES.pumpCommand);
}

export function clampDuration(value: number): number {
  if (!Number.isFinite(value)) {
    return DURATION_DEFAULT_S;
  }
  return Math.min(DURATION_MAX_S, Math.max(DURATION_MIN_S, Math.round(value)));
}

export function isValidDuration(value: number): boolean {
  return Number.isInteger(value) && value >= DURATION_MIN_S && value <= DURATION_MAX_S;
}

/* ============================================================
   COMMAND STATE MACHINE
   Requested -> Sent -> Received -> Started -> Completed,
   plus the terminal states Rejected and Expired.
   ============================================================ */

export const COMMAND_STEPS = [
  "requested",
  "sent",
  "received",
  "started",
  "completed",
] as const;

export type CommandStep = (typeof COMMAND_STEPS)[number];

export type PumpCommandPhase = "idle" | CommandStep | "rejected" | "expired";

export type CommandEvent =
  | { type: "request" }
  | { type: "sent" }
  | { type: "ack"; state: AckEventData["state"] }
  | { type: "reset" };

export function isTerminalPhase(phase: PumpCommandPhase): boolean {
  return phase === "completed" || phase === "rejected" || phase === "expired";
}

export function stepIndex(phase: PumpCommandPhase): number {
  return COMMAND_STEPS.indexOf(phase as CommandStep);
}

export function phaseFromAck(state: AckEventData["state"]): PumpCommandPhase {
  switch (state) {
    case "received":
      return "received";
    case "started":
      return "started";
    case "done":
      return "completed";
    case "rejected":
      return "rejected";
    case "expired":
      return "expired";
    default:
      return "idle";
  }
}

/**
 * Pure transition. An out-of-order or repeated event never moves the phase
 * backwards, and an acknowledgement never invents a step that did not happen.
 */
export function reduceCommand(
  phase: PumpCommandPhase,
  event: CommandEvent,
): PumpCommandPhase {
  if (event.type === "reset") {
    return "idle";
  }

  if (event.type === "request") {
    return phase === "idle" || isTerminalPhase(phase) ? "requested" : phase;
  }

  if (event.type === "sent") {
    return phase === "requested" ? "sent" : phase;
  }

  const next = phaseFromAck(event.state);
  if (next === "idle") {
    return phase;
  }

  // A terminal acknowledgement is final for this command.
  if (next === "rejected" || next === "expired") {
    return next;
  }

  const currentIndex = stepIndex(phase);
  const nextIndex = stepIndex(next);
  return nextIndex > currentIndex ? next : phase;
}
