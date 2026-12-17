"use client";

import { create } from "zustand";

import { fetchSafetyEvaluations, fetchSafetyStatus } from "@/lib/api";
import type { SafetyEvaluation, SafetyStatus } from "@/lib/types";

export type SafetyPhase = "idle" | "loading" | "ready" | "error";

const EVALUATION_LIMIT = 100;

interface SafetyState {
  phase: SafetyPhase;
  status: SafetyStatus | null;
  evaluations: SafetyEvaluation[];
  error: string | null;
  setPhase: (phase: SafetyPhase) => void;
  applyStatus: (status: SafetyStatus) => void;
  applyEvaluations: (evaluations: SafetyEvaluation[]) => void;
  applyEvaluation: (evaluation: SafetyEvaluation) => void;
  setError: (error: string | null) => void;
  refresh: () => Promise<void>;
  reset: () => void;
}

const INITIAL = {
  phase: "idle" as SafetyPhase,
  status: null as SafetyStatus | null,
  evaluations: [] as SafetyEvaluation[],
  error: null as string | null,
};

function mergeEvaluation(
  evaluations: SafetyEvaluation[],
  incoming: SafetyEvaluation,
): SafetyEvaluation[] {
  const next = evaluations.filter((item) => item.evaluation_id !== incoming.evaluation_id);
  next.push(incoming);
  return next
    .sort(
      (left, right) =>
        right.evaluated_at - left.evaluated_at ||
        right.evaluation_id.localeCompare(left.evaluation_id),
    )
    .slice(0, EVALUATION_LIMIT);
}

/**
 * Read-only safety history. This store never evaluates, authorises or
 * dispatches a command and never displays ALLOW as physical safety proof.
 */
export const useSafetyStore = create<SafetyState>((set, get) => ({
  ...INITIAL,

  setPhase: (phase) => set({ phase }),
  applyStatus: (status) => set({ status, error: null }),
  applyEvaluations: (evaluations) =>
    set({
      evaluations: [...evaluations]
        .sort(
          (left, right) =>
            right.evaluated_at - left.evaluated_at ||
            right.evaluation_id.localeCompare(left.evaluation_id),
        )
        .slice(0, EVALUATION_LIMIT),
      phase: "ready",
      error: null,
    }),
  applyEvaluation: (evaluation) =>
    set((state) => ({
      evaluations: mergeEvaluation(state.evaluations, evaluation),
      error: null,
    })),
  setError: (error) =>
    set((state) => ({
      error,
      phase: error === null ? "ready" : state.status ? state.phase : "error",
    })),

  refresh: async () => {
    if (get().phase === "idle") {
      set({ phase: "loading" });
    }
    try {
      const [status, evaluations] = await Promise.all([
        fetchSafetyStatus(),
        fetchSafetyEvaluations({ limit: 50 }),
      ]);
      set({
        status,
        evaluations: evaluations.evaluations.slice(0, EVALUATION_LIMIT),
        phase: "ready",
        error: null,
      });
    } catch (error) {
      set((state) => ({
        error: error instanceof Error ? error.message : "Safety status could not be loaded",
        phase: state.status ? state.phase : "error",
      }));
    }
  },

  reset: () => set({ ...INITIAL }),
}));

export const selectSafetyStatus = (state: SafetyState) => state.status;
export const selectSafetyEvaluations = (state: SafetyState) => state.evaluations;
export const selectSafetyPhase = (state: SafetyState) => state.phase;
export const selectSafetyError = (state: SafetyState) => state.error;

export const SAFETY_ALERT_TYPE_NAMES = [
  "safety_reservoir_low",
  "safety_runtime_clamped",
  "safety_soak_interval",
  "safety_concurrency_limit",
  "safety_moisture_saturation",
  "safety_data_invalid",
  "safety_node_unavailable",
  "safety_configuration_invalid",
  "kill_switch_active",
  "safety_rule_triggered",
] as const;

export function isSafetyAlertType(type: string): boolean {
  return (SAFETY_ALERT_TYPE_NAMES as readonly string[]).includes(type);
}
