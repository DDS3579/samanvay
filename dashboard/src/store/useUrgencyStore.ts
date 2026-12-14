"use client";

import { create } from "zustand";

import type { UrgencyEventData, UrgencyNodeRecord, UrgencyPayload } from "@/lib/types";

/**
 * Urgency store (S-10).
 *
 * Values come from GET /api/urgency and the `urgency_update` WebSocket event
 * only. The store never computes a score and never fills a missing one with
 * zero.
 */

export type UrgencyPhase = "idle" | "loading" | "ready" | "error";

interface UrgencyState {
  phase: UrgencyPhase;
  nodes: UrgencyNodeRecord[];
  activePack: string | null;
  method: string | null;
  generatedAt: number | null;
  scoredCount: number;
  error: string | null;

  setPhase: (phase: UrgencyPhase) => void;
  setError: (error: string | null) => void;
  applyUrgency: (payload: UrgencyPayload) => void;
  applyEvent: (payload: UrgencyEventData) => void;
  reset: () => void;
}

const INITIAL = {
  phase: "idle" as UrgencyPhase,
  nodes: [] as UrgencyNodeRecord[],
  activePack: null as string | null,
  method: null as string | null,
  generatedAt: null as number | null,
  scoredCount: 0,
  error: null as string | null,
};

function byNodeId(nodes: UrgencyNodeRecord[]): UrgencyNodeRecord[] {
  return [...nodes].sort((left, right) => left.node_id.localeCompare(right.node_id));
}

export const useUrgencyStore = create<UrgencyState>((set, get) => ({
  ...INITIAL,

  setPhase: (phase) => set({ phase }),

  setError: (error) => set({ error, phase: error === null ? get().phase : "error" }),

  applyUrgency: (payload) =>
    set({
      phase: "ready",
      nodes: byNodeId(payload.nodes),
      activePack: payload.active_pack,
      method: payload.method,
      generatedAt: payload.generated_at,
      scoredCount: payload.scored_count,
      error: null,
    }),

  applyEvent: (payload) => {
    const current = get();
    if (current.generatedAt !== null && payload.generated_at < current.generatedAt) {
      return;
    }
    set({
      phase: "ready",
      nodes: byNodeId(payload.nodes),
      activePack: payload.active_pack,
      method: payload.method,
      generatedAt: payload.generated_at,
      scoredCount: payload.scored_count,
      error: null,
    });
  },

  reset: () => set({ ...INITIAL }),
}));

export const selectUrgencyNodes = (state: UrgencyState) => state.nodes;
export const selectUrgencyPhase = (state: UrgencyState) => state.phase;
export const selectUrgencyError = (state: UrgencyState) => state.error;
export const selectUrgencyMethod = (state: UrgencyState) => state.method;
