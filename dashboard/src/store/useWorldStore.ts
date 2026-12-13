"use client";

import { create } from "zustand";

import type {
  AckEventData,
  HealthResponse,
  MeasurementSnapshot,
  NodeListResponse,
  NodeStatusEventData,
  NodeWithMetrics,
  ReadingRecord,
  ReadingEventData,
  WorldSnapshot,
} from "@/lib/types";
import type { LiveNodeStatus } from "@/lib/entities";

/**
 * World data store.
 *
 * CP1 left this empty on purpose. CP2 fills it from REST and /ws only. Every
 * action is idempotent and guards against an older payload overwriting a newer
 * one, because a reconnect can deliver a snapshot that is older than live data.
 */

export type WorldPhase = "idle" | "loading" | "ready" | "error";
export type ConnectionStatus = "idle" | "connecting" | "live" | "reconnecting" | "error";

export type ActivityType = "reading" | "status" | "ack";

export interface ActivityRow {
  id: number;
  ts: number;
  type: ActivityType;
  nodeId: string;
  metric?: string;
  value?: number | null;
  unit?: string;
  state?: string;
  cmdId?: string;
}

export interface ActiveOperation {
  nodeId: string;
  cmdId: string;
  startedAt: number;
}

const ACTIVITY_LIMIT = 12;
const ACTIVITY_COALESCE_SECONDS = 5;

let activitySeq = 0;

function pushActivity(rows: ActivityRow[], row: ActivityRow): ActivityRow[] {
  const last = rows[rows.length - 1];
  if (
    last &&
    last.type === row.type &&
    last.nodeId === row.nodeId &&
    last.metric === row.metric &&
    row.ts - last.ts <= ACTIVITY_COALESCE_SECONDS
  ) {
    return [...rows.slice(0, -1), { ...row, id: last.id }];
  }
  return [...rows, row].slice(-ACTIVITY_LIMIT);
}

function shallowEqual(left: object, right: object): boolean {
  const leftEntries = Object.entries(left);
  const rightEntries = Object.entries(right);
  return (
    leftEntries.length === rightEntries.length &&
    leftEntries.every(([key, value]) => value === (right as Record<string, unknown>)[key])
  );
}

function sameNode(left: NodeWithMetrics, right: NodeWithMetrics): boolean {
  const { metrics: leftMetrics, ...leftFields } = left;
  const { metrics: rightMetrics, ...rightFields } = right;

  return (
    shallowEqual(leftFields, rightFields) &&
    leftMetrics.length === rightMetrics.length &&
    leftMetrics.every((metric, index) => {
      const rightMetric = rightMetrics[index];
      return rightMetric !== undefined && shallowEqual(metric, rightMetric);
    })
  );
}

interface WorldState {
  phase: WorldPhase;
  connection: ConnectionStatus;
  snapshot: WorldSnapshot | null;
  health: HealthResponse | null;
  nodes: NodeListResponse | null;
  latestReadings: Record<string, MeasurementSnapshot>;
  liveStatus: Record<string, LiveNodeStatus>;
  activity: ActivityRow[];
  activeOperations: Record<string, ActiveOperation>;
  lastEventAt: number | null;
  lastUpdatedAt: number | null;
  readings: ReadingRecord[];
  lastAckAt: Record<string, number>;
  /** Newest acknowledgement per node. Display only, never optimistic. */
  lastAck: Record<string, AckEventData>;
  error: string | null;

  setConnection: (connection: ConnectionStatus) => void;
  beginLoad: () => void;
  applyHealth: (health: HealthResponse) => void;
  applyNodes: (nodes: NodeListResponse) => void;
  applyReadings: (readings: ReadingRecord[]) => void;
  applySnapshot: (snapshot: WorldSnapshot) => boolean;
  applyReading: (data: ReadingEventData, timestamp: number) => boolean;
  applyNodeStatus: (data: NodeStatusEventData, timestamp: number) => void;
  applyAck: (data: AckEventData, timestamp: number) => void;
  setError: (error: string | null) => void;
  reset: () => void;
}

const INITIAL = {
  phase: "idle" as WorldPhase,
  connection: "idle" as ConnectionStatus,
  snapshot: null,
  health: null,
  nodes: null,
  latestReadings: {} as Record<string, MeasurementSnapshot>,
  liveStatus: {} as Record<string, LiveNodeStatus>,
  activity: [] as ActivityRow[],
  activeOperations: {} as Record<string, ActiveOperation>,
  lastEventAt: null,
  lastUpdatedAt: null,
  readings: [] as ReadingRecord[],
  lastAckAt: {} as Record<string, number>,
  lastAck: {} as Record<string, AckEventData>,
  error: null,
};

export const useWorldStore = create<WorldState>((set, get) => ({
  ...INITIAL,

  setConnection: (connection) => set({ connection }),

  // Connection state is owned by the stream, not by a REST load.
  beginLoad: () =>
    set((state) => ({
      phase: state.snapshot === null ? "loading" : state.phase,
    })),

  applyHealth: (health) =>
    set((state) => ({
      health,
      snapshot: state.snapshot,
    })),

  applyNodes: (nodes) => set({ nodes }),

  applyReadings: (readings) =>
    set((state) => {
      const byId = new Map(state.readings.map((reading) => [reading.id, reading]));
      for (const reading of readings) {
        byId.set(reading.id, reading);
      }

      return {
        readings: [...byId.values()]
          .sort((left, right) => left.ts - right.ts || left.id - right.id)
          .slice(-500),
      };
    }),

  applySnapshot: (snapshot) => {
    const current = get().snapshot;
    if (current !== null && snapshot.timestamp < current.timestamp) {
      return false;
    }

    const farms = snapshot.farms.map((farm) => {
      const previous = current?.farms.find((candidate) => candidate.node_id === farm.node_id);
      return previous && sameNode(previous, farm) ? previous : farm;
    });
    const stableFarms =
      current &&
      farms.length === current.farms.length &&
      farms.every((farm, index) => farm === current.farms[index])
        ? current.farms
        : farms;
    const previousReservoir =
      current !== null && current.reservoir?.node_id === snapshot.reservoir?.node_id
        ? current.reservoir
        : null;
    const reservoir =
      previousReservoir && snapshot.reservoir && sameNode(previousReservoir, snapshot.reservoir)
        ? previousReservoir
        : snapshot.reservoir;
    const reconciledSnapshot =
      stableFarms === snapshot.farms && reservoir === snapshot.reservoir
        ? snapshot
        : { ...snapshot, farms: stableFarms, reservoir };

    // Live status overlays older than the snapshot are already reflected in it.
    const liveStatus: Record<string, LiveNodeStatus> = {};
    for (const [nodeId, entry] of Object.entries(get().liveStatus)) {
      if (entry.receivedAt >= snapshot.timestamp) {
        liveStatus[nodeId] = entry;
      }
    }

    set({
      snapshot: reconciledSnapshot,
      phase: "ready",
      liveStatus,
      lastUpdatedAt: reconciledSnapshot.timestamp * 1000,
      error: null,
    });
    return true;
  },

  applyReading: (data, timestamp) => {
    if (!Number.isFinite(timestamp)) {
      return false;
    }

    const key = `${data.node_id}:${data.metric}`;
    const existing = get().latestReadings[key];
    const snapshot = get().snapshot;
    const node =
      snapshot?.reservoir?.node_id === data.node_id
        ? snapshot.reservoir
        : snapshot?.farms.find((farm) => farm.node_id === data.node_id);
    const snapshotAt = node?.metrics.find((metric) => metric.metric === data.metric)?.received_at;

    if (
      (existing?.received_at != null && timestamp < existing.received_at) ||
      (snapshotAt != null && timestamp < snapshotAt)
    ) {
      return false;
    }

    const measurement: MeasurementSnapshot = {
      metric: data.metric,
      value: data.value,
      raw: data.value,
      unit: data.unit,
      received_at: timestamp,
      age_seconds: 0,
      quality: data.quality,
      calibrated: false,
    };

    set((state) => ({
      latestReadings: { ...state.latestReadings, [key]: measurement },
      activity: pushActivity(state.activity, {
        id: ++activitySeq,
        ts: timestamp,
        type: "reading",
        nodeId: data.node_id,
        metric: data.metric,
        value: data.value,
        unit: data.unit,
      }),
      lastEventAt: timestamp,
    }));
    return true;
  },

  applyNodeStatus: (data, timestamp) => {
    if (
      !Number.isFinite(timestamp) ||
      timestamp < (get().snapshot?.timestamp ?? Number.NEGATIVE_INFINITY)
    ) {
      return;
    }
    const existing = get().liveStatus[data.node_id];
    if (existing && timestamp < existing.receivedAt) {
      return;
    }

    set((state) => ({
      liveStatus: {
        ...state.liveStatus,
        [data.node_id]: { state: data.state, last_seen: data.last_seen, receivedAt: timestamp },
      },
      activity: pushActivity(state.activity, {
        id: ++activitySeq,
        ts: timestamp,
        type: "status",
        nodeId: data.node_id,
        state: data.state,
      }),
      lastEventAt: timestamp,
    }));
  },

  applyAck: (data, timestamp) => {
    if (
      !Number.isFinite(timestamp) ||
      timestamp < (get().snapshot?.timestamp ?? Number.NEGATIVE_INFINITY) ||
      timestamp < (get().lastAckAt[data.node_id] ?? Number.NEGATIVE_INFINITY)
    ) {
      return;
    }

    const active = { ...get().activeOperations };
    if (data.state === "started" && data.pump_on) {
      active[data.node_id] = { nodeId: data.node_id, cmdId: data.cmd_id, startedAt: timestamp };
    } else {
      delete active[data.node_id];
    }

    set((state) => ({
      activeOperations: active,
      lastAckAt: { ...state.lastAckAt, [data.node_id]: timestamp },
      lastAck: { ...state.lastAck, [data.node_id]: data },
      activity: pushActivity(state.activity, {
        id: ++activitySeq,
        ts: timestamp,
        type: "ack",
        nodeId: data.node_id,
        state: data.state,
        cmdId: data.cmd_id,
      }),
      lastEventAt: timestamp,
    }));
  },

  setError: (error) =>
    set((state) => ({
      error,
      phase: error === null ? state.phase : "error",
    })),

  reset: () => set({ ...INITIAL }),
}));

export const selectSnapshot = (state: WorldState) => state.snapshot;
export const selectConnection = (state: WorldState) => state.connection;
export const selectActivity = (state: WorldState) => state.activity;
export const selectActiveOperations = (state: WorldState) => state.activeOperations;
export const selectLatestReadings = (state: WorldState) => state.latestReadings;
export const selectLiveStatus = (state: WorldState) => state.liveStatus;
export const selectReadings = (state: WorldState) => state.readings;
