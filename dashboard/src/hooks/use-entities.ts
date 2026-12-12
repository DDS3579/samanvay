"use client";

import { useMemo } from "react";

import { useNowSecondsRounded } from "@/components/ui/freshness";
import {
  buildEntities,
  buildEntity,
  findNodeInSnapshot,
  type EntitySource,
} from "@/lib/entities";
import type { MeasurementSnapshot } from "@/lib/types";
import { packFor } from "@/lib/pack";
import {
  selectLatestReadings,
  selectLiveStatus,
  selectSnapshot,
  useWorldStore,
} from "@/store/useWorldStore";

/**
 * Entities rebuilt from the snapshot plus live overlays. The clock updates
 * once per second so stale status changes at the 60-second threshold.
 */
export function useEntities() {
  const snapshot = useWorldStore(selectSnapshot);
  const latestReadings = useWorldStore(selectLatestReadings);
  const liveStatus = useWorldStore(selectLiveStatus);
  const now = useNowSecondsRounded(1);

  const pack = useMemo(() => packFor(snapshot?.active_pack), [snapshot?.active_pack]);

  const entities = useMemo(
    () => buildEntities(snapshot, { latestReadings, liveStatus, now }),
    [snapshot, latestReadings, liveStatus, now],
  );

  return { snapshot, pack, entities };
}

/**
 * Subscribe one visual entity to only its own live readings and status.
 * The shallow selector keeps other nodes' sensor events from rerendering it.
 */
export function useEntity(entityId: string | null) {
  const sourceSelector = useMemo(() => createEntitySourceSelector(entityId), [entityId]);
  const readingsSelector = useMemo(() => createNodeReadingsSelector(entityId), [entityId]);
  const source = useWorldStore(sourceSelector);
  const latestReadings = useWorldStore(readingsSelector);
  const liveStatus = useWorldStore((state) =>
    entityId ? state.liveStatus[entityId] : undefined,
  );
  const activePack = useWorldStore((state) => state.snapshot?.active_pack ?? null);
  const now = useNowSecondsRounded(1);
  const pack = useMemo(() => packFor(activePack), [activePack]);

  const entity = useMemo(() => {
    if (!entityId || !source) {
      return null;
    }

    return buildEntity(
      source,
      source.node_type === "reservoir" ? "resource" : "consumer",
      {
        latestReadings,
        liveStatus: liveStatus ? { [entityId]: liveStatus } : undefined,
        now,
      },
    );
  }, [entityId, latestReadings, liveStatus, now, source]);

  return { pack, entity };
}

function createEntitySourceSelector(entityId: string | null) {
  let previous: EntitySource | null = null;
  return (state: ReturnType<typeof useWorldStore.getState>): EntitySource | null => {
    const node = entityId ? findNodeInSnapshot(state.snapshot, entityId) : null;
    if (!node) {
      previous = null;
      return null;
    }

    const next: EntitySource = {
      node_id: node.node_id,
      node_type: node.node_type,
      deployment_status: node.deployment_status,
      connection_state: node.connection_state,
      metrics: node.metrics,
    };
    if (previous && sameEntitySource(previous, next)) {
      return previous;
    }
    previous = next;
    return next;
  };
}

function sameEntitySource(left: EntitySource, right: EntitySource): boolean {
  return (
    left.node_id === right.node_id &&
    left.node_type === right.node_type &&
    left.deployment_status === right.deployment_status &&
    left.connection_state === right.connection_state &&
    left.metrics.length === right.metrics.length &&
    left.metrics.every((metric, index) => {
      const other = right.metrics[index];
      return (
        other !== undefined &&
        metric.metric === other.metric &&
        metric.value === other.value &&
        metric.raw === other.raw &&
        metric.unit === other.unit &&
        metric.received_at === other.received_at &&
        metric.quality === other.quality &&
        metric.calibrated === other.calibrated
      );
    })
  );
}

function createNodeReadingsSelector(entityId: string | null) {
  let previous: Record<string, MeasurementSnapshot> = {};
  return (state: ReturnType<typeof useWorldStore.getState>) => {
    const prefix = entityId ? `${entityId}:` : "";
    const next = Object.fromEntries(
      Object.entries(state.latestReadings).filter(([key]) => prefix && key.startsWith(prefix)),
    );
    const keys = Object.keys(next);
    if (
      keys.length === Object.keys(previous).length &&
      keys.every((key) => previous[key] === next[key])
    ) {
      return previous;
    }
    previous = next;
    return previous;
  };
}
