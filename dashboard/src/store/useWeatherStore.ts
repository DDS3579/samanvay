"use client";

import { create } from "zustand";

import { fetchWeather } from "@/lib/api";
import type { WeatherData, WeatherInsight } from "@/lib/types";

export type WeatherPhase = "idle" | "loading" | "ready" | "error";

interface WeatherState {
  phase: WeatherPhase;
  weather: WeatherData | null;
  insights: WeatherInsight[];
  error: string | null;
  setPhase: (phase: WeatherPhase) => void;
  applyWeather: (weather: WeatherData) => void;
  pruneExpiredInsights: (now?: number) => void;
  setError: (error: string | null) => void;
  refresh: () => Promise<void>;
  reset: () => void;
}

/** Deduplicate by insight ID and keep only active, unexpired insights. */
export function activeWeatherInsights(
  raw: WeatherInsight[] | null | undefined,
  nowSeconds: number = Date.now() / 1000,
): WeatherInsight[] {
  const seen = new Set<string>();
  const result: WeatherInsight[] = [];
  for (const item of raw ?? []) {
    if (!item || typeof item.id !== "string" || typeof item.type !== "string") {
      continue;
    }
    if (item.status !== "active") {
      continue;
    }
    if (typeof item.valid_until !== "number" || item.valid_until <= nowSeconds) {
      continue;
    }
    if (seen.has(item.id)) {
      continue;
    }
    seen.add(item.id);
    result.push(item);
  }
  return result;
}

export const useWeatherStore = create<WeatherState>((set, get) => ({
  phase: "idle",
  weather: null,
  insights: [],
  error: null,

  setPhase: (phase) => set({ phase }),
  applyWeather: (weather) =>
    set(() => {
      const incoming =
        weather.weather_intelligence?.insights ?? weather.insights ?? [];
      return {
        weather,
        // A new forecast replaces old insights; absent insights become obsolete.
        insights: activeWeatherInsights(incoming),
        phase: "ready",
        error: null,
      };
    }),
  pruneExpiredInsights: (now) =>
    set((state) => {
      const next = activeWeatherInsights(
        state.insights,
        now ?? Date.now() / 1000,
      );
      return next.length === state.insights.length ? state : { insights: next };
    }),
  setError: (error) =>
    set((state) => ({
      error,
      phase: error === null ? "ready" : state.weather ? "ready" : "error",
    })),

  refresh: async () => {
    if (get().phase === "idle") {
      set({ phase: "loading" });
    }
    try {
      const weather = await fetchWeather();
      set({
        weather,
        insights: activeWeatherInsights(
          weather.weather_intelligence?.insights ?? weather.insights ?? [],
        ),
        phase: "ready",
        error: null,
      });
    } catch (error) {
      set((state) => ({
        error:
          error instanceof Error && error.message
            ? error.message
            : "Weather could not be loaded",
        phase: state.weather ? state.phase : "error",
      }));
    }
  },

  reset: () => set({ phase: "idle", weather: null, insights: [], error: null }),
}));

export const selectWeather = (state: WeatherState) => state.weather;
export const selectWeatherInsights = (state: WeatherState) => state.insights;
export const selectWeatherPhase = (state: WeatherState) => state.phase;
export const selectWeatherError = (state: WeatherState) => state.error;
