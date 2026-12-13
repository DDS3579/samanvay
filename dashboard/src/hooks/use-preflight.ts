"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { useNowSecondsRounded } from "@/components/ui/freshness";
import { fetchHealth, fetchNodes, fetchState } from "@/lib/api";
import { computeReadiness, type ReadinessReport } from "@/lib/readiness";
import { useWorldStore } from "@/store/useWorldStore";

const POLL_MS = 15_000;
const MIN_GAP_MS = 2_000;

/**
 * Preflight data refresh. Polls on a slow cadence and refreshes again when a
 * relevant live event arrives (node_status, reading, state_update, ack). A
 * failed refresh keeps the last values; the connection banner reports the
 * failure. Readiness is always computed from the timestamps of the data
 * itself, never from the time of the refresh.
 */
export function usePreflight(): { report: ReadinessReport; checkedAt: number | null } {
  const health = useWorldStore((state) => state.health);
  const snapshot = useWorldStore((state) => state.snapshot);
  const lastEventAt = useWorldStore((state) => state.lastEventAt);
  const now = useNowSecondsRounded(1);

  const [checkedAt, setCheckedAt] = useState<number | null>(null);
  const lastRunRef = useRef(0);

  const refresh = useCallback(async () => {
    const startedAt = Date.now();
    if (startedAt - lastRunRef.current < MIN_GAP_MS) {
      return;
    }
    lastRunRef.current = startedAt;

    try {
      const [nextHealth, nextNodes, nextSnapshot] = await Promise.all([
        fetchHealth(),
        fetchNodes(),
        fetchState(),
      ]);
      const store = useWorldStore.getState();
      store.applyHealth(nextHealth);
      store.applyNodes(nextNodes);
      store.applySnapshot(nextSnapshot);
      setCheckedAt(Math.floor(Date.now() / 1000));
    } catch {
      // Keep the previous picture. The connection banner shows the outage.
    }
  }, []);

  useEffect(() => {
    const timer = setInterval(() => {
      void refresh();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  // Refresh shortly after a live event, so a burst of telemetry causes one poll.
  useEffect(() => {
    if (lastEventAt === null) {
      return;
    }
    const timer = setTimeout(() => {
      void refresh();
    }, 250);
    return () => clearTimeout(timer);
  }, [lastEventAt, refresh]);

  const report = computeReadiness({ health, snapshot, now });

  return { report, checkedAt };
}
