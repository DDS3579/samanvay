"use client";

import { useEffect } from "react";

import {
  fetchActuationStatus,
  fetchAlerts,
  fetchAllocationPreview,
  fetchCommands,
  fetchControlState,
  fetchHealth,
  fetchNodes,
  fetchReadings,
  fetchReservoirForecast,
  fetchSafetyEvaluations,
  fetchSafetyStatus,
  fetchState,
  fetchUrgency,
  fetchWeather,
  websocketUrl,
} from "@/lib/api";
import { createWorldStream } from "@/lib/realtime";
import {
  isAckEvent,
  isAgentAdviceEvent,
  isAgentDecisionEvent,
  isAlertEvent,
  isAllocationPreview,
  isCommandRecord,
  isNodeStatusEvent,
  isReadingEvent,
  isReservoirForecast,
  isSafetyEvaluation,
  isUrgencyEvent,
  isWeatherData,
  isWorldSnapshot,
} from "@/lib/guards";
import type {
  HealthResponse,
  NodeListResponse,
} from "@/lib/types";
import { useAgentsStore } from "@/store/useAgentsStore";
import { useAlertsStore } from "@/store/useAlertsStore";
import { useAllocationStore } from "@/store/useAllocationStore";
import { useCommandsStore } from "@/store/useCommandsStore";
import { useControlStore } from "@/store/useControlStore";
import { useReservoirForecastStore } from "@/store/useReservoirForecastStore";
import { useSafetyStore } from "@/store/useSafetyStore";
import { useUrgencyStore } from "@/store/useUrgencyStore";
import { useWeatherStore } from "@/store/useWeatherStore";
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
      const urgencyPhase = useUrgencyStore.getState();
      if (urgencyPhase.phase === "idle") {
        urgencyPhase.setPhase("loading");
      }
      const allocationPhase = useAllocationStore.getState();
      if (allocationPhase.phase === "idle") {
        allocationPhase.setPhase("loading");
      }
      const safetyPhase = useSafetyStore.getState();
      if (safetyPhase.phase === "idle") {
        safetyPhase.setPhase("loading");
      }
      const controlPhase = useControlStore.getState();
      if (controlPhase.phase === "idle") {
        controlPhase.setPhase("loading");
      }
      const reservoirForecastPhase = useReservoirForecastStore.getState();
      if (reservoirForecastPhase.phase === "idle") {
        reservoirForecastPhase.setPhase("loading");
      }
      const weatherPhase = useWeatherStore.getState();
      if (weatherPhase.phase === "idle") {
        weatherPhase.setPhase("loading");
      }

      try {
        const agentsRequest = useAgentsStore.getState().load();
        const readingsRequest = fetchReadings({ limit: 100 }, signal).then(
          (readings) => ({ readings }),
          (error: unknown) => ({ error }),
        );
        const alertsRequest = fetchAlerts({ limit: 100 }, signal).then(
          (alerts) => ({ alerts }),
          (error: unknown) => ({ error }),
        );
        const urgencyRequest = fetchUrgency(signal).then(
          (urgency) => ({ urgency }),
          (error: unknown) => ({ error }),
        );
        const allocationRequest = fetchAllocationPreview(signal).then(
          (allocation) => ({ allocation }),
          (error: unknown) => ({ error }),
        );
        const commandsRequest = fetchCommands({ limit: 50 }, signal).then(
          (commands) => ({ commands }),
          (error: unknown) => ({ error }),
        );
        const actuationRequest = fetchActuationStatus(signal).then(
          (status) => ({ status }),
          (error: unknown) => ({ error }),
        );
        const safetyStatusRequest = fetchSafetyStatus(signal).then(
          (status) => ({ status }),
          (error: unknown) => ({ error }),
        );
        const safetyEvaluationsRequest = fetchSafetyEvaluations({ limit: 50 }, signal).then(
          (evaluations) => ({ evaluations }),
          (error: unknown) => ({ error }),
        );
        const controlRequest = fetchControlState(signal).then(
          (control) => ({ control }),
          (error: unknown) => ({ error }),
        );
        const reservoirForecastRequest = fetchReservoirForecast(signal).then(
          (forecast) => ({ forecast }),
          (error: unknown) => ({ error }),
        );
        const weatherRequest = fetchWeather(signal).then(
          (weather) => ({ weather }),
          (error: unknown) => ({ error }),
        );
        const [
          health,
          state,
          nodes,
          readingsResult,
          alertsResult,
          urgencyResult,
          allocationResult,
          commandsResult,
          actuationResult,
          safetyStatusResult,
          safetyEvaluationsResult,
          controlResult,
          reservoirForecastResult,
          weatherResult,
        ] = await Promise.all([
          fetchHealth(signal) as Promise<HealthResponse>,
          fetchState(signal),
          fetchNodes(signal) as Promise<NodeListResponse>,
          readingsRequest,
          alertsRequest,
          urgencyRequest,
          allocationRequest,
          commandsRequest,
          actuationRequest,
          safetyStatusRequest,
          safetyEvaluationsRequest,
          controlRequest,
          reservoirForecastRequest,
          weatherRequest,
        ]);
        await agentsRequest;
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
        const urgency = useUrgencyStore.getState();
        if ("urgency" in urgencyResult) {
          urgency.applyUrgency(urgencyResult.urgency);
        } else {
          urgency.setError("Urgency could not be loaded");
        }
        const allocation = useAllocationStore.getState();
        if ("allocation" in allocationResult) {
          allocation.applyPreview(allocationResult.allocation);
        } else {
          allocation.setError("Allocation preview could not be loaded");
        }
        const commands = useCommandsStore.getState();
        if ("commands" in commandsResult) {
          commands.applyCommands(commandsResult.commands.commands);
        } else {
          commands.setError("Command history could not be loaded");
        }
        if ("status" in actuationResult) {
          commands.applyStatus(actuationResult.status);
        }
        const safety = useSafetyStore.getState();
        if ("status" in safetyStatusResult) {
          safety.applyStatus(safetyStatusResult.status);
        }
        if ("evaluations" in safetyEvaluationsResult) {
          safety.applyEvaluations(safetyEvaluationsResult.evaluations.evaluations);
        } else {
          safety.setError("Safety status could not be loaded");
        }
        const control = useControlStore.getState();
        if ("control" in controlResult) {
          control.applyStatus(controlResult.control);
        } else {
          control.setError("Control state could not be loaded");
        }
        const reservoirForecast = useReservoirForecastStore.getState();
        if ("forecast" in reservoirForecastResult) {
          reservoirForecast.applyForecast(reservoirForecastResult.forecast);
        } else {
          reservoirForecast.setError("Reservoir forecast could not be loaded");
        }
        const weatherStore = useWeatherStore.getState();
        if ("weather" in weatherResult) {
          weatherStore.applyWeather(weatherResult.weather);
        } else {
          weatherStore.setError("Weather could not be loaded");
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
        useUrgencyStore.getState().setError("Urgency could not be loaded");
        useAllocationStore.getState().setError("Allocation preview could not be loaded");
        useCommandsStore.getState().setError("Command history could not be loaded");
        useSafetyStore.getState().setError("Safety status could not be loaded");
        useControlStore.getState().setError("Control state could not be loaded");
        useReservoirForecastStore.getState().setError("Reservoir forecast could not be loaded");
        useWeatherStore.getState().setError("Weather could not be loaded");
        useAgentsStore.getState().setError("Agent graph status could not be loaded");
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
          case "urgency_update":
            if (isUrgencyEvent(envelope.data)) {
              useUrgencyStore.getState().applyEvent(envelope.data);
            } else {
              console.debug("[samanvay ws] Ignored malformed urgency_update event", envelope);
            }
            break;
          case "command":
          case "command_update":
            if (isCommandRecord(envelope.data)) {
              useCommandsStore.getState().applyCommand(envelope.data);
            } else {
              console.debug("[samanvay ws] Ignored malformed command event", envelope);
            }
            break;
          case "allocation_preview":
            if (isAllocationPreview(envelope.data)) {
              useAllocationStore.getState().applyPreview(envelope.data);
            } else {
              console.debug(
                "[samanvay ws] Ignored malformed allocation_preview event",
                envelope,
              );
            }
            break;
          case "alert":
          case "alert_update":
          case "safety_alert":
            if (isAlertEvent(envelope.data)) {
              useAlertsStore.getState().applyAlert(envelope.data, envelope.timestamp);
            } else {
              console.debug("[samanvay ws] Ignored malformed alert event", envelope);
            }
            break;
          case "safety_result":
            if (isSafetyEvaluation(envelope.data)) {
              useSafetyStore.getState().applyEvaluation(envelope.data);
            } else {
              console.debug("[samanvay ws] Ignored malformed safety_result event", envelope);
            }
            break;
          case "reservoir_forecast_update":
            if (isReservoirForecast(envelope.data)) {
              useReservoirForecastStore.getState().applyForecast(envelope.data);
            } else {
              console.debug(
                "[samanvay ws] Ignored malformed reservoir_forecast_update event",
                envelope,
              );
            }
            break;
          case "weather_update":
            if (isWeatherData(envelope.data)) {
              useWeatherStore.getState().applyWeather(envelope.data);
            } else {
              console.debug(
                "[samanvay ws] Ignored malformed weather_update event",
                envelope,
              );
            }
            break;
          case "decision":
            if (isAgentDecisionEvent(envelope.data)) {
              useAgentsStore.getState().applyDecisionEvent(envelope.data);
            } else {
              console.debug("[samanvay ws] Ignored malformed decision event", envelope);
            }
            break;
          case "advice_new":
            if (isAgentAdviceEvent(envelope.data)) {
              useAgentsStore.getState().applyAdviceEvent(envelope.data);
            } else {
              console.debug("[samanvay ws] Ignored malformed advice_new event", envelope);
            }
            break;
          case "control_mode_changed":
          case "drought_mode_changed":
          case "kill_switch_activated":
          case "kill_switch_released":
          case "kill_switch_stop_update":
            void useControlStore.getState().refresh();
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
