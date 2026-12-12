/**
 * Status resolution for one node or resource card.
 *
 * One primary state per card. First match wins, in this order:
 *   1. reserved deployment        -> not_deployed
 *   2. explicit offline           -> offline
 *   3. active node, no valid data -> awaiting_data
 *   4. latest required data stale -> stale
 *   5. valid critical condition   -> critical
 *   6. warning or attention       -> attention
 *   7. valid fresh data           -> healthy
 */

export const STALE_AFTER_SECONDS = 60;

export type StatusKey =
  | "not_deployed"
  | "offline"
  | "awaiting_data"
  | "stale"
  | "critical"
  | "attention"
  | "healthy";

export type DeploymentStatus = "active" | "reserved";
export type ConnectionState = "online" | "offline" | "unknown";

export interface NodeStatusInput {
  /** `deployment_status` from the backend. Reserved slots are never online. */
  deploymentStatus?: DeploymentStatus | null;
  /** `connection_state` from the backend. */
  connectionState?: ConnectionState | null;
  /** True only when the node has at least one valid reading with a real value. */
  hasValidReading?: boolean;
  /** Age of the newest required reading, in seconds. */
  latestReadingAgeSeconds?: number | null;
  /** True only when a backend-confirmed critical condition applies. */
  critical?: boolean;
  /** True only when a backend-confirmed warning or attention applies. */
  attention?: boolean;
}

export function resolveStatus(input: NodeStatusInput): StatusKey {
  if (input.deploymentStatus === "reserved") {
    return "not_deployed";
  }

  if (input.connectionState === "offline") {
    return "offline";
  }

  if (!input.hasValidReading) {
    return "awaiting_data";
  }

  const age = input.latestReadingAgeSeconds;
  if (age === null || age === undefined || !Number.isFinite(age) || age >= STALE_AFTER_SECONDS) {
    return "stale";
  }

  if (input.critical === true) {
    return "critical";
  }

  if (input.attention === true) {
    return "attention";
  }

  return "healthy";
}

export const STATUS_ORDER: readonly StatusKey[] = [
  "not_deployed",
  "offline",
  "awaiting_data",
  "stale",
  "critical",
  "attention",
  "healthy",
];
