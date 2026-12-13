"use client";

import { useEffect } from "react";

import {
  fetchAlerts,
  fetchHealth,
  fetchNodes,
  fetchReadings,
  fetchState,
  websocketUrl,
} from "@/lib/api";
import { createWorldStream } from "@/lib/realtime";
import {
  isAckEvent,
  isAlertEvent,
  isNodeStatusEvent,
  isReadingEvent,
  isWorldSnapshot,
} from "@/lib/guards";
import type {
  HealthResponse,
  NodeListResponse,
} from "@/lib/types";
import { useAlertsStore } from "@/store/useAlertsStore";
import { useWorldStore } from "@/store/useWorldStore";

/**
 * One connection manager for the whole app: initial REST load, then the live
 * /ws stream with reconnect. Mount it once, in the app shell.
 */
export function useWorldData() {
  useEffect(() => {
    let disposed = false;
    let abort: AbortController | null = null;
    let stream: { close: () => void } | null = null;
    let socketOpen = false;

    const load = async () => {
      abort?.abort();
      abort = new AbortController();
      const { signal } = abort;
      const store = useWorldStore.getState();

      store.beginLoad();
      const alertsStore = useAlertsStore.getState();
      if (alertsStore.phase === "idle") {
        alertsStore.setPhase("loading");
      }

      try {
        const readingsRequest = fetchReadings({ limit: 100 }, signal).then(
          (readings) => ({ readings }),
          (error: unknown) => ({ error }),
        );
        const alertsRequest = fetchAlerts({ limit: 100 }, signal).then(
          (alerts) => ({ alerts }),
          (error: unknown) => ({ error }),
        );
        const [health, state, nodes, readingsResult, alertsResult] = await Promise.all([
          fetchHealth(signal) as Promise<HealthResponse>,
          fetchState(signal),
          fetchNodes(signal) as Promise<NodeListResponse>,
          readingsRequest,
          alertsRequest,
        ]);
        if (disposed || signal.aborted) {
          return;
        }
        const current = useWorldStore.getState();
        current.applyHealth(health);
        current.applySnapshot(state);
        current.applyNodes(nodes);
        if ("readings" in readingsResult) {
          current.applyReadings(readingsResult.readings);
        } else {
          console.error("[samanvay api] Failed to load reading history", readingsResult.error);
        }
        const alerts = useAlertsStore.getState();
        if ("alerts" in alertsResult) {
          alerts.applyAlerts(alertsResult.alerts.alerts);
        } else {
          alerts.setError(
            alertsResult.error instanceof Error
              ? alertsResult.error.message
              : "Alerts could not be loaded",
          );
        }
        if (socketOpen) {
          current.setConnection("live");
          current.setError(null);
        }
      } catch (error) {
        if (disposed || signal.aborted) {
          return;
        }
        if (error instanceof DOMException && error.name === "AbortError") {
          return;
        }
        const current = useWorldStore.getState();
        current.setConnection("error");
        current.setError(error instanceof Error ? error.message : "Backend unreachable");
        useAlertsStore.getState().setError("Alerts could not be loaded");
      }
    };

    useWorldStore.getState().setConnection("connecting");
    void load();

    const url = websocketUrl();
    if (!url) {
      useWorldStore.getState().setConnection("error");
      useWorldStore.getState().setError("NEXT_PUBLIC_BACKEND_URL is not set");
      return () => {
        disposed = true;
        abort?.abort();
      };
    }

    stream = createWorldStream(url, {
      onOpen: () => {
        socketOpen = true;
        useWorldStore.getState().setConnection("live");
        // Refetch on every open, including reconnects, then reconcile.
        void load();
      },
      onEvent: (envelope) => {
        const store = useWorldStore.getState();
        switch (envelope.event) {
          case "state_update":
            if (isWorldSnapshot(envelope.data)) {
              store.applySnapshot(envelope.data);
            } else {
              console.debug("[samanvay ws] Ignored malformed state_update event", envelope);
            }
            break;
          case "reading":
            if (isReadingEvent(envelope.data)) {
              store.applyReading(envelope.data, envelope.timestamp);
            } else {
              console.debug("[samanvay ws] Ignored malformed reading event", envelope);
            }
            break;
          case "node_status":
            if (isNodeStatusEvent(envelope.data)) {
              store.applyNodeStatus(envelope.data, envelope.timestamp);
            } else {
              console.debug("[samanvay ws] Ignored malformed node_status event", envelope);
            }
            break;
          case "ack":
            if (isAckEvent(envelope.data)) {
              store.applyAck(envelope.data, envelope.timestamp);
            } else {
              console.debug("[samanvay ws] Ignored malformed ack event", envelope);
            }
            break;
          case "alert":
          case "alert_update":
            if (isAlertEvent(envelope.data)) {
              useAlertsStore.getState().applyAlert(envelope.data, envelope.timestamp);
            } else {
              console.debug("[samanvay ws] Ignored malformed alert event", envelope);
            }
            break;
          default:
            break;
        }
      },
      onClose: () => {
        socketOpen = false;
        const store = useWorldStore.getState();
        if (store.connection !== "error") {
          store.setConnection("reconnecting");
        }
      },
    }, {
      onLog: (message: string, detail?: unknown) => {
        console.debug(`[samanvay ws] ${message}`, detail ?? "");
      },
    });

    return () => {
      disposed = true;
      abort?.abort();
      stream?.close();
    };
  }, []);
}
