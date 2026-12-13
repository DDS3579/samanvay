"use client";

import { create } from "zustand";

/**
 * Presentation-local state only.
 *
 * Nothing here touches operational data: no sensor reset, no pump command, no
 * mode change, no alert change. `reset()` clears this store and nothing else.
 */

export const PRESENTATION_STEPS = [
  "attract",
  "status",
  "decision",
  "benchmark",
  "try",
] as const;

export type PresentationStep = (typeof PRESENTATION_STEPS)[number];

interface PresentationState {
  step: PresentationStep;
  /** Steps the visitor has already reached in this run. */
  visited: PresentationStep[];
  /** When the guided run started. Null until "Begin Demonstration". */
  startedAt: number | null;
  /** Time of the last step change, for the transition timestamp. */
  lastTransitionAt: number | null;

  begin: () => void;
  next: () => void;
  back: () => void;
  goTo: (step: PresentationStep) => void;
  reset: () => void;
}

const INITIAL = {
  step: "attract" as PresentationStep,
  visited: ["attract"] as PresentationStep[],
  startedAt: null,
  lastTransitionAt: null,
};

function nowMs(): number {
  return Date.now();
}

export const usePresentationStore = create<PresentationState>((set, get) => ({
  ...INITIAL,

  begin: () =>
    set({
      step: "status",
      visited: ["attract", "status"],
      startedAt: nowMs(),
      lastTransitionAt: nowMs(),
    }),

  next: () => {
    const index = PRESENTATION_STEPS.indexOf(get().step);
    const step = PRESENTATION_STEPS[(index + 1) % PRESENTATION_STEPS.length];
    const visited = get().visited.includes(step)
      ? get().visited
      : [...get().visited, step];
    set({ step, visited, lastTransitionAt: nowMs() });
  },

  back: () => {
    const index = PRESENTATION_STEPS.indexOf(get().step);
    const step = PRESENTATION_STEPS[Math.max(0, index - 1)];
    set({ step, lastTransitionAt: nowMs() });
  },

  goTo: (step) => {
    const visited = get().visited.includes(step)
      ? get().visited
      : [...get().visited, step];
    set({ step, visited, lastTransitionAt: nowMs() });
  },

  reset: () => set({ ...INITIAL, visited: ["attract"] }),
}));
