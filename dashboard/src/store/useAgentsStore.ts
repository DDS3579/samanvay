"use client";

import { create } from "zustand";

import {
  fetchAgentDecision,
  fetchAgentDecisions,
  fetchAgentStatus,
  runAgentCycle,
} from "@/lib/api";
import type {
  AgentAdviceEventData,
  AgentDecisionEventData,
  AgentDecisionListResponse,
  AgentDecisionRecord,
  AgentDecisionSummary,
  AgentGraphStatus,
} from "@/lib/types";

export type AgentsPhase = "idle" | "loading" | "ready" | "error";

export interface LiveAgentProgress {
  cycle_id: string | null;
  active_node: string | null;
  node_results: Record<string, unknown>[];
  last_event_timestamp: number | null;
}

interface AgentsState {
  phase: AgentsPhase;
  status: AgentGraphStatus | null;
  decisions: AgentDecisionSummary[];
  total: number;
  selected: AgentDecisionRecord | null;
  selectedLoading: boolean;
  live: LiveAgentProgress | null;
  lastAdvice: AgentAdviceEventData | null;
  running: boolean;
  error: string | null;
  actionError: string | null;

  load: () => Promise<void>;
  loadDecision: (cycleId: string) => Promise<void>;
  run: () => Promise<void>;
  applyDecisionEvent: (event: AgentDecisionEventData) => void;
  applyAdviceEvent: (event: AgentAdviceEventData) => void;
  setError: (error: string | null) => void;
  reset: () => void;
}

const INITIAL = {
  phase: "idle" as AgentsPhase,
  status: null as AgentGraphStatus | null,
  decisions: [] as AgentDecisionSummary[],
  total: 0,
  selected: null as AgentDecisionRecord | null,
  selectedLoading: false,
  live: null as LiveAgentProgress | null,
  lastAdvice: null as AgentAdviceEventData | null,
  running: false,
  error: null as string | null,
  actionError: null as string | null,
};

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function summaryFromDecision(decision: AgentDecisionRecord): AgentDecisionSummary {
  const plan = decision.plan;
  const safety = decision.safety;
  return {
    cycle_id: decision.cycle_id,
    status: decision.status,
    mode: decision.mode ?? null,
    trigger: decision.trigger,
    provenance: decision.provenance ?? null,
    duration_ms: decision.duration_ms ?? null,
    observed_at: decision.observed_at ?? null,
    started_at: decision.started_at,
    finished_at: decision.finished_at ?? null,
    snapshot_ref: decision.snapshot_ref ?? null,
    plan_status: plan?.status ?? null,
    plan_id: plan?.plan_id ?? null,
    allocated_count: plan?.summary?.allocated_count ?? 0,
    proposal_count: decision.proposals?.length ?? 0,
    unavailable_proposals:
      decision.proposals?.filter((proposal) => proposal.status !== "valid").length ?? 0,
    safety_status: safety?.status ?? null,
    safety_counts: safety?.counts ?? {},
    command_count: decision.commands?.length ?? 0,
    system_explanation: decision.explanation?.system ?? null,
    error_count: decision.errors?.length ?? 0,
  };
}

export const useAgentsStore = create<AgentsState>((set, get) => ({
  ...INITIAL,

  load: async () => {
    if (get().phase === "idle") {
      set({ phase: "loading" });
    }
    try {
      const [status, decisions] = await Promise.all([
        fetchAgentStatus(),
        fetchAgentDecisions({ limit: 50 }),
      ]);
      const list: AgentDecisionListResponse = decisions;
      const current = get();
      let selected = current.selected;
      if (
        selected === null &&
        list.decisions.length > 0 &&
        typeof list.decisions[0].cycle_id === "string"
      ) {
        try {
          selected = await fetchAgentDecision(list.decisions[0].cycle_id);
        } catch {
          selected = null;
        }
      }
      set({
        status,
        decisions: list.decisions,
        total: list.total,
        selected,
        phase: "ready",
        error: null,
        live:
          status.execution.status === "running"
            ? {
                cycle_id: status.execution.active_cycle_id,
                active_node: status.execution.active_node,
                node_results: current.live?.node_results ?? [],
                last_event_timestamp: current.live?.last_event_timestamp ?? null,
              }
            : null,
      });
    } catch (error) {
      set((state) => ({
        phase: state.status ? "ready" : "error",
        error: errorText(error, "Agent graph status could not be loaded"),
      }));
    }
  },

  loadDecision: async (cycleId: string) => {
    set({ selectedLoading: true, actionError: null });
    try {
      const decision = await fetchAgentDecision(cycleId);
      set({ selected: decision, selectedLoading: false });
    } catch (error) {
      set({
        selectedLoading: false,
        actionError: errorText(error, "Decision record could not be loaded"),
      });
    }
  },

  run: async () => {
    if (get().running) {
      return;
    }
    set({ running: true, actionError: null });
    try {
      const decision = await runAgentCycle({ trigger: "dashboard" });
      set((state) => ({
        selected: decision,
        running: false,
        live: null,
        decisions: [
          summaryFromDecision(decision),
          ...state.decisions.filter((item) => item.cycle_id !== decision.cycle_id),
        ],
        total: state.decisions.some((item) => item.cycle_id === decision.cycle_id)
          ? state.total
          : state.total + 1,
      }));
      // Refresh graph status (counts, latest summary) after a completed run.
      try {
        const status = await fetchAgentStatus();
        set({ status });
      } catch {
        // The completed decision is still shown; status refresh is best effort.
      }
    } catch (error) {
      set({
        running: false,
        actionError: errorText(error, "Decision cycle could not be started"),
      });
    }
  },

  applyDecisionEvent: (event) => {
    if (event.status === "running") {
      const nodeResult = event.node_result;
      set((state) => ({
        live: {
          cycle_id: event.cycle_id,
          active_node: event.active_node ?? event.node ?? null,
          node_results: nodeResult
            ? [...(state.live?.node_results ?? []), nodeResult as unknown as Record<string, unknown>]
            : state.live?.node_results ?? [],
          last_event_timestamp: event.timestamp ?? null,
        },
        status: state.status
          ? {
              ...state.status,
              execution: {
                status: "running",
                active_cycle_id: event.cycle_id,
                active_node: event.active_node ?? event.node ?? null,
              },
            }
          : state.status,
      }));
      return;
    }
    if (event.status === "busy") {
      return;
    }
    const decision = event as unknown as AgentDecisionRecord;
    if (typeof decision.trigger === "string" && typeof decision.started_at === "number") {
      set((state) => {
        const summary = summaryFromDecision(decision);
        const exists = state.decisions.some((item) => item.cycle_id === decision.cycle_id);
        return {
          selected:
            state.selected === null || state.selected.cycle_id === decision.cycle_id
              ? decision
              : state.selected,
          decisions: exists
            ? state.decisions.map((item) =>
                item.cycle_id === decision.cycle_id ? summary : item,
              )
            : [summary, ...state.decisions],
          total: exists ? state.total : state.total + 1,
          live: state.live?.cycle_id === decision.cycle_id ? null : state.live,
          status: state.status
            ? {
                ...state.status,
                execution:
                  state.status.execution.active_cycle_id === decision.cycle_id ||
                  state.live?.cycle_id === decision.cycle_id
                    ? { status: "idle", active_cycle_id: null, active_node: null }
                    : state.status.execution,
                latest: summary,
                total: exists ? state.status.total : state.status.total + 1,
              }
            : state.status,
        };
      });
    }
  },

  applyAdviceEvent: (event) => {
    set({ lastAdvice: event });
  },

  setError: (error) => set({ error }),

  reset: () => set({ ...INITIAL }),
}));
