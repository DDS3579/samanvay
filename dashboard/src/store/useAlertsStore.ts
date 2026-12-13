"use client";

import { create } from "zustand";

import type { AlertCounts, AlertRecord } from "@/lib/types";

/**
 * Alerts store.
 *
 * Alerts come from GET /api/alerts and the live /ws stream only. The store
 * never invents an alert and never resolves one on its own: only a backend
 * payload changes the state.
 */

export type AlertPhase = "idle" | "loading" | "ready" | "error";

const ALERT_LIMIT = 200;
const SEVERITY_RANK = { critical: 0, warning: 1, info: 2 } as const;

interface AlertsState {
  phase: AlertPhase;
  alerts: AlertRecord[];
  error: string | null;
  lastEventAt: number | null;

  setPhase: (phase: AlertPhase) => void;
  setError: (error: string | null) => void;
  applyAlerts: (alerts: AlertRecord[]) => void;
  applyAlert: (alert: AlertRecord, eventAt?: number) => void;
  reset: () => void;
}

const INITIAL = {
  phase: "idle" as AlertPhase,
  alerts: [] as AlertRecord[],
  error: null,
  lastEventAt: null,
};

function mergeAlert(alerts: AlertRecord[], incoming: AlertRecord): AlertRecord[] {
  const existing = alerts.find((alert) => alert.id === incoming.id);
  const merged = existing
    ? alerts.map((alert) => (alert.id === incoming.id ? { ...alert, ...incoming } : alert))
    : [incoming, ...alerts];
  return merged
    .sort((left, right) => right.created_at - left.created_at || right.id.localeCompare(left.id))
    .slice(0, ALERT_LIMIT);
}

export const useAlertsStore = create<AlertsState>((set) => ({
  ...INITIAL,

  setPhase: (phase) => set({ phase }),
  setError: (error) => set({ error, phase: error === null ? "ready" : "error" }),

  applyAlerts: (alerts) =>
    set({
      alerts: [...alerts]
        .sort((left, right) => right.created_at - left.created_at || right.id.localeCompare(left.id))
        .slice(0, ALERT_LIMIT),
      phase: "ready",
      error: null,
    }),

  applyAlert: (alert, eventAt) =>
    set((state) => ({
      alerts: mergeAlert(state.alerts, alert),
      phase: "ready",
      error: null,
      lastEventAt: eventAt ?? state.lastEventAt,
    })),

  reset: () => set({ ...INITIAL }),
}));

export function isOpenAlert(alert: AlertRecord): boolean {
  return alert.status === "active" || alert.status === "acknowledged";
}

export function openAlerts(alerts: AlertRecord[]): AlertRecord[] {
  return alerts.filter(isOpenAlert);
}

/** Highest severity first; newest first inside one severity. */
export function sortByPriority(alerts: AlertRecord[]): AlertRecord[] {
  return [...alerts].sort((left, right) => {
    const severity = SEVERITY_RANK[left.severity] - SEVERITY_RANK[right.severity];
    if (severity !== 0) {
      return severity;
    }
    return right.last_observed_at - left.last_observed_at;
  });
}

export function alertCounts(alerts: AlertRecord[]): AlertCounts {
  const counts: AlertCounts = {
    active: 0,
    acknowledged: 0,
    open: 0,
    critical: 0,
    warning: 0,
    info: 0,
  };
  for (const alert of alerts) {
    if (alert.status === "resolved") {
      continue;
    }
    counts[alert.status] += 1;
    counts.open += 1;
    counts[alert.severity] += 1;
  }
  return counts;
}

export function alertsForNode(alerts: AlertRecord[], nodeId: string): AlertRecord[] {
  return alerts.filter((alert) => alert.node_id === nodeId);
}

export const selectAlerts = (state: AlertsState) => state.alerts;
export const selectAlertPhase = (state: AlertsState) => state.phase;
export const selectAlertError = (state: AlertsState) => state.error;
