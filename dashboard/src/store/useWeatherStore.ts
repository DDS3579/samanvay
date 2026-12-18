"use client";

import { create } from "zustand";

import { fetchWeather } from "@/lib/api";
import type { WeatherData } from "@/lib/types";

export type WeatherPhase = "idle" | "loading" | "ready" | "error";

interface WeatherState {
  phase: WeatherPhase;
  weather: WeatherData | null;
  error: string | null;
  setPhase: (phase: WeatherPhase) => void;
  applyWeather: (weather: WeatherData) => void;
  setError: (error: string | null) => void;
  refresh: () => Promise<void>;
  reset: () => void;
}

export const useWeatherStore = create<WeatherState>((set, get) => ({
  phase: "idle",
  weather: null,
  error: null,

  setPhase: (phase) => set({ phase }),
  applyWeather: (weather) => set({ weather, phase: "ready", error: null }),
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
      set({ weather, phase: "ready", error: null });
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

  reset: () => set({ phase: "idle", weather: null, error: null }),
}));

export const selectWeather = (state: WeatherState) => state.weather;
export const selectWeatherPhase = (state: WeatherState) => state.phase;
export const selectWeatherError = (state: WeatherState) => state.error;
