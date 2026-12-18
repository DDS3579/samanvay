"use client";

import { create } from "zustand";

import { fetchReservoirForecast } from "@/lib/api";
import type { ReservoirForecast } from "@/lib/types";

export type ReservoirForecastPhase = "idle" | "loading" | "ready" | "error";

interface ReservoirForecastState {
  phase: ReservoirForecastPhase;
  forecast: ReservoirForecast | null;
  error: string | null;
  setPhase: (phase: ReservoirForecastPhase) => void;
  applyForecast: (forecast: ReservoirForecast) => void;
  setError: (error: string | null) => void;
  refresh: () => Promise<void>;
  reset: () => void;
}

export const useReservoirForecastStore = create<ReservoirForecastState>((set, get) => ({
  phase: "idle",
  forecast: null,
  error: null,

  setPhase: (phase) => set({ phase }),
  applyForecast: (forecast) => set({ forecast, phase: "ready", error: null }),
  setError: (error) =>
    set((state) => ({
      error,
      phase: error === null ? "ready" : state.forecast ? "ready" : "error",
    })),

  refresh: async () => {
    if (get().phase === "idle") {
      set({ phase: "loading" });
    }
    try {
      const forecast = await fetchReservoirForecast();
      set({ forecast, phase: "ready", error: null });
    } catch (error) {
      set((state) => ({
        error:
          error instanceof Error && error.message
            ? error.message
            : "Reservoir forecast could not be loaded",
        phase: state.forecast ? state.phase : "error",
      }));
    }
  },

  reset: () => set({ phase: "idle", forecast: null, error: null }),
}));

export const selectReservoirForecast = (state: ReservoirForecastState) => state.forecast;
export const selectReservoirForecastPhase = (state: ReservoirForecastState) => state.phase;
