/**
 * Preflight readiness rules (D-06).
 *
 * Every item is derived from a real API payload. Nothing defaults to Ready:
 * a missing value is Unknown, and a 200 OK from /api/health alone can never
 * make the overall result Ready.
 */

import type { TranslationKey } from "@/i18n";
import { STALE_AFTER_SECONDS } from "@/lib/status";
import type { HealthResponse, NodeWithMetrics, WorldSnapshot } from "@/lib/types";

export type ReadinessStatus = "ready" | "warning" | "not_ready" | "unknown";

export type OverallReadiness = "ready" | "ready_with_warnings" | "not_ready" | "unknown";

export type ReadinessId =
  | "backend"
  | "mqtt"
  | "database"
  | "nodes"
  | "freshness"
  | "calibration"
  | "reservoir"
  | "mode"
  | "emergency_stop";

export interface ReadinessItem {
  id: ReadinessId;
  status: ReadinessStatus;
  /** A required item can hold the overall result back. */
  required: boolean;
  labelKey: TranslationKey;
  descriptionKey: TranslationKey;
  checkKey: TranslationKey;
  detailKey: TranslationKey;
  detailVars?: Record<string, string | number>;
  href: string | null;
}

export interface ReadinessReport {
  items: ReadinessItem[];
  overall: OverallReadiness;
  overallKey: TranslationKey;
}

export interface ReadinessInput {
  health: HealthResponse | null;
  snapshot: WorldSnapshot | null;
  now: number;
  /** Reporting interval in seconds, per node type. */
  farmIntervalS?: number;
  reservoirIntervalS?: number;
  /** Falls back to the deployment block, then to the contract defaults. */
  requiredFarmIds?: string[];
  reservoirId?: string;
}

export const FARM_REPORT_INTERVAL_S = 10;
export const RESERVOIR_REPORT_INTERVAL_S = 5;
export const DEFAULT_REQUIRED_FARM_IDS = ["farm_a", "farm_b"] as const;
export const DEFAULT_RESERVOIR_ID = "reservoir";

const SEVERITY: Record<ReadinessStatus, number> = {
  ready: 0,
  warning: 1,
  unknown: 2,
  not_ready: 3,
};

/** The most severe status wins. */
export function worstStatus(statuses: ReadinessStatus[]): ReadinessStatus {
  return statuses.reduce<ReadinessStatus>(
    (worst, status) => (SEVERITY[status] > SEVERITY[worst] ? status : worst),
    "ready",
  );
}

export function overallFromItems(items: ReadinessItem[]): OverallReadiness {
  const required = items.filter((item) => item.required);
  if (required.some((item) => item.status === "not_ready")) {
    return "not_ready";
  }
  if (required.some((item) => item.status === "unknown")) {
    return "unknown";
  }
  if (items.some((item) => item.status === "warning")) {
    return "ready_with_warnings";
  }
  // An informational item (for example the unconnected kill switch) cannot
  // hold the whole system back, but it must never hide a required problem.
  if (items.every((item) => item.status === "ready" || !item.required)) {
    return "ready";
  }
  return "unknown";
}

const OVERALL_KEYS: Record<OverallReadiness, TranslationKey> = {
  ready: "readiness.overall.ready",
  ready_with_warnings: "readiness.overall.ready_with_warnings",
  not_ready: "readiness.overall.not_ready",
  unknown: "readiness.overall.unknown",
};

export const READINESS_STATUS_KEYS: Record<ReadinessStatus, TranslationKey> = {
  ready: "readiness.status.ready",
  warning: "readiness.status.warning",
  not_ready: "readiness.status.not_ready",
  unknown: "readiness.status.unknown",
};

interface NodeReading {
  node: NodeWithMetrics | null;
  newestAt: number | null;
  age: number | null;
}

function findNode(snapshot: WorldSnapshot | null, id: string): NodeWithMetrics | null {
  if (!snapshot) {
    return null;
  }
  if (snapshot.reservoir?.node_id === id) {
    return snapshot.reservoir;
  }
  return snapshot.farms.find((farm) => farm.node_id === id) ?? null;
}

function readingFor(node: NodeWithMetrics | null, now: number): NodeReading {
  if (!node) {
    return { node: null, newestAt: null, age: null };
  }

  const valid = node.metrics.filter(
    (metric) => metric.value !== null && metric.quality !== "missing",
  );
  if (valid.length === 0) {
    return { node, newestAt: null, age: null };
  }

  const newestAt = Math.max(...valid.map((metric) => metric.received_at ?? 0));
  return {
    node,
    newestAt: newestAt > 0 ? newestAt : null,
    age: newestAt > 0 ? Math.max(0, Math.round(now - newestAt)) : null,
  };
}

/** Late: older than the reporting interval. Stale: at or beyond the shared limit. */
function freshnessStatus(reading: NodeReading, intervalS: number): ReadinessStatus {
  if (reading.age === null) {
    return "not_ready";
  }
  if (reading.age >= STALE_AFTER_SECONDS) {
    return "warning";
  }
  if (reading.age > intervalS) {
    return "warning";
  }
  return "ready";
}

function freshnessItem(
  id: "freshness" | "reservoir",
  labelKey: TranslationKey,
  descriptionKey: TranslationKey,
  checkKey: TranslationKey,
  readings: NodeReading[],
  intervalS: number,
  href: string,
): ReadinessItem {
  const status = worstStatus(readings.map((reading) => freshnessStatus(reading, intervalS)));
  const freshest = readings
    .filter((reading) => reading.age !== null)
    .sort((left, right) => (left.age ?? 0) - (right.age ?? 0))[0];
  const oldestAge = readings
    .map((reading) => reading.age)
    .filter((age): age is number => age !== null)
    .sort((left, right) => right - left)[0];

  if (readings.every((reading) => reading.node === null)) {
    return {
      id,
      status: "not_ready",
      required: true,
      labelKey,
      descriptionKey,
      checkKey,
      detailKey: "readiness.detail.node_missing",
      href,
    };
  }

  if (readings.some((reading) => reading.age === null)) {
    return {
      id,
      status,
      required: true,
      labelKey,
      descriptionKey,
      checkKey,
      detailKey: "readiness.detail.freshness_missing",
      href,
    };
  }

  if (status === "warning") {
    return {
      id,
      status,
      required: true,
      labelKey,
      descriptionKey,
      checkKey,
      detailKey:
        (oldestAge ?? 0) >= STALE_AFTER_SECONDS
          ? "readiness.detail.freshness_stale"
          : "readiness.detail.freshness_late",
      detailVars: { age: oldestAge ?? 0, interval: intervalS },
      href,
    };
  }

  return {
    id,
    status: "ready",
    required: true,
    labelKey,
    descriptionKey,
    checkKey,
    detailKey: "readiness.detail.freshness_ok",
    detailVars: { age: freshest?.age ?? 0, interval: intervalS },
    href,
  };
}

export function computeReadiness(input: ReadinessInput): ReadinessReport {
  const { health, snapshot, now } = input;
  const farmIntervalS = input.farmIntervalS ?? FARM_REPORT_INTERVAL_S;
  const reservoirIntervalS = input.reservoirIntervalS ?? RESERVOIR_REPORT_INTERVAL_S;
  const farmIds =
    input.requiredFarmIds ??
    snapshot?.deployment.active_farm_ids ??
    [...DEFAULT_REQUIRED_FARM_IDS];
  const reservoirId =
    input.reservoirId ?? snapshot?.deployment.reservoir_node_id ?? DEFAULT_RESERVOIR_ID;

  const items: ReadinessItem[] = [];

  // 1. Backend health. A degraded answer is a warning, not a failure, because
  //    the dependent items below carry the specific cause.
  items.push({
    id: "backend",
    status:
      health === null ? "unknown" : health.status === "ok" ? "ready" : "warning",
    required: true,
    labelKey: "readiness.item.backend",
    descriptionKey: "readiness.item.backend.desc",
    checkKey: "readiness.item.backend.check",
    detailKey:
      health === null
        ? "readiness.detail.health_missing"
        : health.status === "ok"
          ? "readiness.detail.health_ok"
          : "readiness.detail.health_degraded",
    href: "/",
  });

  // 2. MQTT broker.
  const mqttConnected = health?.mqtt.connected ?? null;
  items.push({
    id: "mqtt",
    status:
      mqttConnected === null ? "unknown" : mqttConnected ? "ready" : "not_ready",
    required: true,
    labelKey: "readiness.item.mqtt",
    descriptionKey: "readiness.item.mqtt.desc",
    checkKey: "readiness.item.mqtt.check",
    detailKey:
      mqttConnected === null
        ? "readiness.detail.health_missing"
        : mqttConnected
          ? "readiness.detail.mqtt_on"
          : "readiness.detail.mqtt_off",
    href: "/",
  });

  // 3. Database.
  const databaseConnected = health?.database.connected ?? null;
  items.push({
    id: "database",
    status:
      databaseConnected === null
        ? "unknown"
        : databaseConnected
          ? "ready"
          : "not_ready",
    required: true,
    labelKey: "readiness.item.database",
    descriptionKey: "readiness.item.database.desc",
    checkKey: "readiness.item.database.check",
    detailKey:
      databaseConnected === null
        ? "readiness.detail.health_missing"
        : databaseConnected
          ? "readiness.detail.db_on"
          : "readiness.detail.db_off",
    href: "/",
  });

  // 4. Required active nodes: presence and reachability.
  const requiredIds = [...farmIds, reservoirId];
  const nodeStates = requiredIds.map((id) => findNode(snapshot, id));
  const missingCount = nodeStates.filter((node) => node === null).length;
  const offlineCount = nodeStates.filter(
    (node) => node !== null && node.connection_state === "offline",
  ).length;
  const unknownCount = nodeStates.filter(
    (node) => node !== null && node.connection_state === "unknown",
  ).length;

  const nodeStatus: ReadinessStatus =
    missingCount > 0 || offlineCount > 0
      ? "not_ready"
      : unknownCount > 0
        ? "unknown"
        : snapshot === null
          ? "unknown"
          : "ready";

  items.push({
    id: "nodes",
    status: nodeStatus,
    required: true,
    labelKey: "readiness.item.nodes",
    descriptionKey: "readiness.item.nodes.desc",
    checkKey: "readiness.item.nodes.check",
    detailKey:
      missingCount > 0
        ? "readiness.detail.nodes_missing"
        : offlineCount > 0
          ? "readiness.detail.nodes_offline"
          : unknownCount > 0
            ? "readiness.detail.nodes_unknown"
            : snapshot === null
              ? "readiness.detail.health_missing"
              : "readiness.detail.nodes_online",
    detailVars: { count: missingCount + offlineCount + unknownCount, total: requiredIds.length },
    href: "/farms",
  });

  // 5. Telemetry freshness for the required nodes.
  const farmReadings = farmIds.map((id) => readingFor(findNode(snapshot, id), now));
  const farmFreshness = freshnessItem(
    "freshness",
    "readiness.item.freshness",
    "readiness.item.freshness.desc",
    "readiness.item.freshness.check",
    farmReadings,
    farmIntervalS,
    "/farms",
  );
  items.push(farmFreshness);

  // 6. Calibration evidence. The API has none, so this stays Unknown.
  items.push({
    id: "calibration",
    status: "unknown",
    required: true,
    labelKey: "readiness.item.calibration",
    descriptionKey: "readiness.item.calibration.desc",
    checkKey: "readiness.item.calibration.check",
    detailKey: "readiness.detail.calibration_none",
    href: "/farms",
  });

  // 7. Reservoir reporting. No fill percentage is computed anywhere.
  items.push(
    freshnessItem(
      "reservoir",
      "readiness.item.reservoir",
      "readiness.item.reservoir.desc",
      "readiness.item.reservoir.check",
      [readingFor(findNode(snapshot, reservoirId), now)],
      reservoirIntervalS,
      "/",
    ),
  );

  // 8. Operating mode from the backend.
  const mode = snapshot?.mode ?? health?.mode ?? null;
  const modeKnown = mode !== null && ["auto", "manual", "observe"].includes(mode);
  items.push({
    id: "mode",
    status: mode === null ? "unknown" : modeKnown ? "ready" : "unknown",
    required: true,
    labelKey: "readiness.item.mode",
    descriptionKey: "readiness.item.mode.desc",
    checkKey: "readiness.item.mode.check",
    detailKey: modeKnown
      ? "readiness.detail.mode_known"
      : "readiness.detail.mode_unknown",
    detailVars: { mode: mode ?? "" },
    href: "/control",
  });

  // 9. Emergency stop. Informational: the physical kill switch covers this.
  items.push({
    id: "emergency_stop",
    status: "unknown",
    required: false,
    labelKey: "readiness.item.estop",
    descriptionKey: "readiness.item.estop.desc",
    checkKey: "readiness.item.estop.check",
    detailKey: "readiness.detail.estop",
    href: "/control",
  });

  const overall = overallFromItems(items);
  return { items, overall, overallKey: OVERALL_KEYS[overall] };
}
