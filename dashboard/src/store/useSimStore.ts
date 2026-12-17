"use client";

import { create } from "zustand";

import {
  fetchSimScenarios,
  fetchSimStatus,
  pauseSimulation,
  resetSimulation,
  resumeSimulation,
  setSimulationSpeed,
  startSimulation,
  stopSimulation,
} from "@/lib/api";
import type { SimScenario, SimStatus } from "@/lib/types";

export type SimPhase = "idle" | "loading" | "ready" | "error";
export type SimBusy = "start" | "pause" | "resume" | "stop" | "reset" | "speed" | null;

interface SimState {
  status: SimStatus | null;
  scenarios: SimScenario[];
  phase: SimPhase;
  busy: SimBusy;
  error: string | null;
  setStatus: (status: SimStatus) => void;
  setScenarios: (scenarios: SimScenario[]) => void;
  setError: (error: string | null) => void;
  setBusy: (busy: SimBusy) => void;
  refresh: () => Promise<void>;
  loadScenarios: () => Promise<void>;
  start: (scenarioId: string, seed?: number, speed?: number) => Promise<boolean>;
  pause: () => Promise<boolean>;
  resume: () => Promise<boolean>;
  stop: () => Promise<boolean>;
  reset: () => Promise<boolean>;
  speed: (value: number) => Promise<boolean>;
  resetStore: () => void;
}

async function messageOf(error: unknown, fallback: string): Promise<string> {
  return error instanceof Error && error.message ? error.message : fallback;
}

export const useSimStore = create<SimState>((set, get) => ({
  status: null,
  scenarios: [],
  phase: "idle",
  busy: null,
  error: null,

  setStatus: (status) => set({ status, phase: "ready", error: null }),
  setScenarios: (scenarios) => set({ scenarios }),
  setError: (error) => set({ error }),
  setBusy: (busy) => set({ busy }),

  refresh: async () => {
    if (get().phase === "idle") {
      set({ phase: "loading" });
    }
    try {
      const status = await fetchSimStatus();
      set({ status, phase: "ready" });
    } catch (error) {
      const message = await messageOf(error, "Simulation status is unavailable");
      set((state) => ({ error: message, phase: state.status ? state.phase : "error" }));
    }
  },

  loadScenarios: async () => {
    try {
      const response = await fetchSimScenarios();
      set({ scenarios: response.scenarios });
    } catch (error) {
      set({ error: await messageOf(error, "Simulation scenarios are unavailable") });
    }
  },

  start: async (scenarioId, seed, speed) => {
    set({ busy: "start", error: null });
    try {
      const status = await startSimulation({
        scenario_id: scenarioId,
        ...(seed !== undefined && Number.isFinite(seed) ? { seed } : {}),
        ...(speed !== undefined ? { speed } : {}),
      });
      set({ status, phase: "ready", busy: null });
      return true;
    } catch (error) {
      set({ busy: null, error: await messageOf(error, "Simulation could not start") });
      return false;
    }
  },

  pause: async () => {
    set({ busy: "pause", error: null });
    try {
      set({ status: await pauseSimulation(), busy: null });
      return true;
    } catch (error) {
      set({ busy: null, error: await messageOf(error, "Simulation could not pause") });
      return false;
    }
  },

  resume: async () => {
    set({ busy: "resume", error: null });
    try {
      set({ status: await resumeSimulation(), busy: null });
      return true;
    } catch (error) {
      set({ busy: null, error: await messageOf(error, "Simulation could not resume") });
      return false;
    }
  },

  stop: async () => {
    set({ busy: "stop", error: null });
    try {
      set({ status: await stopSimulation(), busy: null });
      return true;
    } catch (error) {
      set({ busy: null, error: await messageOf(error, "Simulation could not stop") });
      return false;
    }
  },

  reset: async () => {
    set({ busy: "reset", error: null });
    try {
      set({ status: await resetSimulation(), busy: null });
      return true;
    } catch (error) {
      set({ busy: null, error: await messageOf(error, "Simulation could not reset") });
      return false;
    }
  },

  speed: async (value) => {
    set({ busy: "speed", error: null });
    try {
      set({ status: await setSimulationSpeed(value), busy: null });
      return true;
    } catch (error) {
      set({ busy: null, error: await messageOf(error, "Simulation speed could not change") });
      return false;
    }
  },

  resetStore: () =>
    set({ status: null, scenarios: [], phase: "idle", busy: null, error: null }),
}));

export function selectSimStatus(state: SimState): SimStatus | null {
  return state.status;
}
