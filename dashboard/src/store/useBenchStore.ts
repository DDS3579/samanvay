"use client";

import { create } from "zustand";

import {
  fetchBenchResults,
  startBenchRun,
  type BenchResultsQuery,
  type BenchRunBody,
} from "@/lib/api";
import type { BenchResultsResponse, BenchRunStartResponse } from "@/lib/types";

export type BenchPhase = "idle" | "loading" | "ready" | "error";

interface BenchState {
  phase: BenchPhase;
  results: BenchResultsResponse | null;
  error: string | null;
  busy: boolean;
  startError: string | null;
  lastStart: BenchRunStartResponse | null;
  load: (query?: BenchResultsQuery) => Promise<void>;
  start: (body: BenchRunBody) => Promise<BenchRunStartResponse | null>;
  reset: () => void;
}

export const useBenchStore = create<BenchState>((set, get) => ({
  phase: "idle",
  results: null,
  error: null,
  busy: false,
  startError: null,
  lastStart: null,

  load: async (query = {}) => {
    if (get().phase === "idle") {
      set({ phase: "loading" });
    }
    try {
      const results = await fetchBenchResults(query);
      set({ results, phase: "ready", error: null });
    } catch (error) {
      set((state) => ({
        phase: state.results ? "ready" : "error",
        error:
          error instanceof Error && error.message
            ? error.message
            : "Benchmark results could not be loaded",
      }));
    }
  },

  start: async (body) => {
    if (get().busy) {
      return null;
    }
    set({ busy: true, startError: null });
    try {
      const started = await startBenchRun(body);
      set({ lastStart: started });
      await get().load({ experimentId: started.experiment_id });
      return started;
    } catch (error) {
      set({
        startError:
          error instanceof Error && error.message
            ? error.message
            : "Benchmark could not be started",
      });
      return null;
    } finally {
      set({ busy: false });
    }
  },

  reset: () =>
    set({
      phase: "idle",
      results: null,
      error: null,
      busy: false,
      startError: null,
      lastStart: null,
    }),
}));
