"use client";

import { create } from "zustand";

import {
  activateKillSwitch,
  changeOperatingMode,
  deactivateDrought,
  fetchControlHistory,
  fetchControlState,
  releaseKillSwitch,
  requestManualCommand,
} from "@/lib/api";
import type {
  ControlHistory,
  ControlManualResponse,
  ControlStatus,
} from "@/lib/types";

export type ControlPhase = "idle" | "loading" | "ready" | "error";
export type ControlBusy =
  | "mode"
  | "manual"
  | "activate"
  | "release"
  | "drought"
  | null;

interface ControlState {
  phase: ControlPhase;
  status: ControlStatus | null;
  history: ControlHistory | null;
  lastManual: ControlManualResponse | null;
  busy: ControlBusy;
  error: string | null;
  setPhase: (phase: ControlPhase) => void;
  applyStatus: (status: ControlStatus) => void;
  setError: (error: string | null) => void;
  refresh: () => Promise<void>;
  setMode: (mode: string, reason?: string) => Promise<boolean>;
  manual: (nodeId: string, durationS: number, requestId: string) => Promise<boolean>;
  activate: (reason?: string) => Promise<boolean>;
  release: (reason?: string) => Promise<boolean>;
  deactivateDrought: (reason?: string) => Promise<boolean>;
  reset: () => void;
}

function messageOf(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

const INITIAL = {
  phase: "idle" as ControlPhase,
  status: null as ControlStatus | null,
  history: null as ControlHistory | null,
  lastManual: null as ControlManualResponse | null,
  busy: null as ControlBusy,
  error: null as string | null,
};

export const useControlStore = create<ControlState>((set, get) => ({
  ...INITIAL,

  setPhase: (phase) => set({ phase }),
  applyStatus: (status) => set({ status, phase: "ready", error: null }),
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
      const [status, history] = await Promise.all([
        fetchControlState(),
        fetchControlHistory(),
      ]);
      set({ status, history, phase: "ready", error: null });
    } catch (error) {
      set((state) => ({
        error: messageOf(error, "Control state could not be loaded"),
        phase: state.status ? state.phase : "error",
      }));
    }
  },

  setMode: async (mode, reason) => {
    set({ busy: "mode", error: null });
    try {
      const status = await changeOperatingMode({ mode, reason });
      set({ status, busy: null, phase: "ready" });
      void get().refresh();
      return true;
    } catch (error) {
      set({ busy: null, error: messageOf(error, "Operating mode could not change") });
      return false;
    }
  },

  manual: async (nodeId, durationS, requestId) => {
    set({ busy: "manual", error: null, lastManual: null });
    try {
      const result = await requestManualCommand({
        node_id: nodeId,
        duration_s: durationS,
        request_id: requestId,
      });
      set({ lastManual: result, busy: null });
      void get().refresh();
      return true;
    } catch (error) {
      set({ busy: null, error: messageOf(error, "Manual request was rejected") });
      return false;
    }
  },

  activate: async (reason) => {
    set({ busy: "activate", error: null });
    try {
      const status = await activateKillSwitch({ confirm: true, reason });
      set({ status, busy: null, phase: "ready" });
      void get().refresh();
      return true;
    } catch (error) {
      set({ busy: null, error: messageOf(error, "Kill switch could not activate") });
      return false;
    }
  },

  release: async (reason) => {
    set({ busy: "release", error: null });
    try {
      const status = await releaseKillSwitch({ confirm: true, reason });
      set({ status, busy: null, phase: "ready" });
      void get().refresh();
      return true;
    } catch (error) {
      set({ busy: null, error: messageOf(error, "Kill switch release was refused") });
      return false;
    }
  },

  deactivateDrought: async (reason) => {
    set({ busy: "drought", error: null });
    try {
      const status = await deactivateDrought({ confirm: true, reason });
      set({ status, busy: null, phase: "ready" });
      void get().refresh();
      return true;
    } catch (error) {
      set({ busy: null, error: messageOf(error, "Drought mode could not deactivate") });
      return false;
    }
  },

  reset: () => set({ ...INITIAL }),
}));

export const selectControlStatus = (state: ControlState) => state.status;
export const selectControlPhase = (state: ControlState) => state.phase;
export const selectControlError = (state: ControlState) => state.error;
export const selectControlBusy = (state: ControlState) => state.busy;
export const selectLastManual = (state: ControlState) => state.lastManual;
