/**
 * Entity view models derived from a real snapshot. Pure functions only, so the
 * status and freshness rules are testable without a browser.
 *
 * Nothing here invents a value: a missing measurement stays missing.
 */

import { resolveStatus, type NodeStatusInput, type StatusKey } from "@/lib/status";
import type {
  ConnectionStateName,
  DeploymentStatusName,
  MeasurementSnapshot,
  NodeWithMetrics,
  WorldSnapshot,
} from "@/lib/types";

export interface LiveNodeStatus {
  state: "online" | "offline";
  last_seen: number;
  receivedAt: number;
}

export type LatestReadings = Record<string, MeasurementSnapshot>;

export interface EntityView {
  id: string;
  kind: "resource" | "consumer";
  deploymentStatus: DeploymentStatusName;
  connectionState: ConnectionStateName;
  status: StatusKey;
  statusInput: NodeStatusInput;
  metrics: MeasurementSnapshot[];
  newest: MeasurementSnapshot | null;
  hasValidReading: boolean;
  isReserved: boolean;
}

export type EntitySource = Pick<
  NodeWithMetrics,
  "node_id" | "node_type" | "deployment_status" | "connection_state"
> & { metrics: MeasurementSnapshot[] };

export function readingKey(nodeId: string, metric: string): string {
  return `${nodeId}:${metric}`;
}

/**
 * Overlay live `reading` events over the REST snapshot. The newer `received_at`
 * wins, so a delayed REST response cannot overwrite a fresher live value.
 */
export function mergeMetrics(
  node: Pick<NodeWithMetrics, "node_id" | "metrics"> | null,
  latestReadings: LatestReadings,
): MeasurementSnapshot[] {
  if (!node) {
    return [];
  }

  const metrics = new Map<string, MeasurementSnapshot>();
  for (const metric of node.metrics) {
    metrics.set(metric.metric, metric);
  }

  for (const [key, live] of Object.entries(latestReadings)) {
    if (!key.startsWith(`${node.node_id}:`)) {
      continue;
    }
    const existing = metrics.get(live.metric);
    const liveAt = live.received_at ?? 0;
    const existingAt = existing?.received_at ?? 0;
    if (!existing || liveAt >= existingAt) {
      metrics.set(live.metric, live);
    }
  }

  return [...metrics.values()].sort((a, b) => a.metric.localeCompare(b.metric));
}

export function isValidReading(metric: MeasurementSnapshot): boolean {
  return metric.value !== null && metric.quality !== "missing";
}

export function newestValidMetric(metrics: MeasurementSnapshot[]): MeasurementSnapshot | null {
  let newest: MeasurementSnapshot | null = null;
  for (const metric of metrics) {
    if (!isValidReading(metric)) {
      continue;
    }
    const at = metric.received_at ?? 0;
    if (newest === null || at > (newest.received_at ?? 0)) {
      newest = metric;
    }
  }
  return newest;
}

export function statusInputFor(
  node: {
    node_id: string;
    deployment_status: DeploymentStatusName;
    connection_state: ConnectionStateName;
  },
  metrics: MeasurementSnapshot[],
  liveStatus: Record<string, LiveNodeStatus> | undefined,
  now: number,
): NodeStatusInput {
  const overlay = liveStatus?.[node.node_id];
  const connectionState = overlay?.state ?? node.connection_state;

  const valid = metrics.filter(isValidReading);
  let latestReadingAgeSeconds: number | null = null;

  if (valid.length > 0) {
    const newestAt = Math.max(...valid.map((metric) => metric.received_at ?? 0));
    latestReadingAgeSeconds = newestAt > 0 ? Math.max(0, now - newestAt) : null;
  }

  return {
    deploymentStatus: node.deployment_status,
    connectionState,
    hasValidReading: valid.length > 0,
    latestReadingAgeSeconds,
    // Alerts and decisions are not implemented, so no critical or attention
    // flag can be raised yet. Both stay false instead of being guessed.
    critical: false,
    attention: false,
  };
}

function toEntity(
  node: EntitySource | null,
  kind: "resource" | "consumer",
  latestReadings: LatestReadings,
  liveStatus: Record<string, LiveNodeStatus> | undefined,
  now: number,
): EntityView | null {
  if (!node) {
    return null;
  }

  const metrics =
    node.deployment_status === "reserved" ? [] : mergeMetrics(node, latestReadings);
  const statusInput = statusInputFor(node, metrics, liveStatus, now);
  const valid = metrics.filter(isValidReading);

  return {
    id: node.node_id,
    kind,
    deploymentStatus: node.deployment_status,
    connectionState: statusInput.connectionState ?? "unknown",
    status: resolveStatus(statusInput),
    statusInput,
    metrics,
    newest: newestValidMetric(metrics),
    hasValidReading: valid.length > 0,
    isReserved: node.deployment_status === "reserved",
  };
}

export function buildEntity(
  node: EntitySource | null,
  kind: "resource" | "consumer",
  options: {
    latestReadings?: LatestReadings;
    liveStatus?: Record<string, LiveNodeStatus>;
    now: number;
  },
): EntityView | null {
  return toEntity(
    node,
    kind,
    options.latestReadings ?? {},
    options.liveStatus,
    options.now,
  );
}

export function buildEntities(
  snapshot: WorldSnapshot | null,
  options: {
    latestReadings?: LatestReadings;
    liveStatus?: Record<string, LiveNodeStatus>;
    now: number;
  },
): EntityView[] {
  if (!snapshot) {
    return [];
  }

  const latestReadings = options.latestReadings ?? {};
  const liveStatus = options.liveStatus;
  const now = options.now;

  const consumers = snapshot.farms
    .map((farm) => toEntity(farm, "consumer", latestReadings, liveStatus, now))
    .filter((entity): entity is EntityView => entity !== null);

  const resource = toEntity(snapshot.reservoir, "resource", latestReadings, liveStatus, now);

  return resource ? [resource, ...consumers] : consumers;
}

export function findEntity(entities: EntityView[], id: string | null): EntityView | null {
  if (!id) {
    return null;
  }
  return entities.find((entity) => entity.id === id) ?? null;
}

/** Node record (with technical fields) for one ID, from the current snapshot. */
export function findNodeInSnapshot(
  snapshot: WorldSnapshot | null,
  id: string,
): NodeWithMetrics | null {
  if (!snapshot) {
    return null;
  }
  if (snapshot.reservoir?.node_id === id) {
    return snapshot.reservoir;
  }
  return snapshot.farms.find((farm) => farm.node_id === id) ?? null;
}
