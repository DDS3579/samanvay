"use client";

import { create } from "zustand";

import type { AllocationEntry, AllocationPreview } from "@/lib/types";

/**
 * Allocation preview store (S-11).
 *
 * The plan is a proposal from the backend. It is never executed here, and a
 * missing budget is never replaced with zero.
 */

export type AllocationPhase = "idle" | "loading" | "ready" | "error";

interface AllocationState {
  phase: AllocationPhase;
  plan: AllocationPreview | null;
  error: string | null;

  setPhase: (phase: AllocationPhase) => void;
  setError: (error: string | null) => void;
  applyPreview: (plan: AllocationPreview) => void;
  reset: () => void;
}

const INITIAL = {
  phase: "idle" as AllocationPhase,
  plan: null as AllocationPreview | null,
  error: null as string | null,
};

export const useAllocationStore = create<AllocationState>((set, get) => ({
  ...INITIAL,

  setPhase: (phase) => set({ phase }),

  setError: (error) => set({ error, phase: error === null ? get().phase : "error" }),

  applyPreview: (plan) =>
    set((state) => {
      if (
        state.plan !== null &&
        Number.isFinite(state.plan.generated_at) &&
        plan.generated_at < state.plan.generated_at
      ) {
        return state;
      }
      return { plan, phase: "ready", error: null };
    }),

  reset: () => set({ ...INITIAL }),
}));

export const selectAllocationPlan = (state: AllocationState) => state.plan;
export const selectAllocationPhase = (state: AllocationState) => state.phase;
export const selectAllocationError = (state: AllocationState) => state.error;

export function allocationForNode(
  plan: AllocationPreview | null,
  nodeId: string | null,
): AllocationEntry | null {
  if (!plan || !nodeId) {
    return null;
  }
  return plan.consumers.find((entry) => entry.node_id === nodeId) ?? null;
}

/** Allocated consumers, highest priority first. */
export function allocatedConsumers(plan: AllocationPreview | null): AllocationEntry[] {
  if (!plan) {
    return [];
  }
  return plan.consumers
    .filter((entry) => entry.allocated && entry.allocated_litres > 0)
    .sort(
      (left, right) =>
        (left.priority_rank ?? Number.MAX_SAFE_INTEGER) -
        (right.priority_rank ?? Number.MAX_SAFE_INTEGER),
    );
}
