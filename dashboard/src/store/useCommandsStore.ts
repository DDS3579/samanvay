"use client";

import { create } from "zustand";

import type { ActuationStatus, CommandRecord } from "@/lib/types";

export type CommandsPhase = "idle" | "loading" | "ready" | "error";

const LIMIT = 100;

interface CommandsState {
  phase: CommandsPhase;
  commands: CommandRecord[];
  status: ActuationStatus | null;
  error: string | null;
  applyCommands: (commands: CommandRecord[]) => void;
  applyCommand: (command: CommandRecord) => void;
  applyStatus: (status: ActuationStatus) => void;
  setPhase: (phase: CommandsPhase) => void;
  setError: (error: string | null) => void;
  reset: () => void;
}

function merge(commands: CommandRecord[], incoming: CommandRecord): CommandRecord[] {
  const next = commands.filter((item) => item.cmd_id !== incoming.cmd_id);
  next.push(incoming);
  return next
    .sort((left, right) => (right.created_at ?? 0) - (left.created_at ?? 0))
    .slice(0, LIMIT);
}

const INITIAL = {
  phase: "idle" as CommandsPhase,
  commands: [] as CommandRecord[],
  status: null,
  error: null,
};

/**
 * Read-only command history. Every record comes from the backend, which marks
 * it as simulation-only. This store never creates or dispatches a command.
 */
export const useCommandsStore = create<CommandsState>((set) => ({
  ...INITIAL,

  applyCommands: (commands) =>
    set({ commands: [...commands].slice(0, LIMIT), phase: "ready", error: null }),

  applyCommand: (command) =>
    set((state) => ({
      commands: merge(state.commands, command),
      phase: "ready",
      error: null,
    })),

  applyStatus: (status) => set({ status }),

  setPhase: (phase) => set({ phase }),
  setError: (error) => set({ error, phase: error === null ? "ready" : "error" }),
  reset: () => set({ ...INITIAL }),
}));

export const selectCommands = (state: CommandsState) => state.commands;
export const selectCommandsPhase = (state: CommandsState) => state.phase;
export const selectActuationStatus = (state: CommandsState) => state.status;
