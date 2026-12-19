import { beforeEach, describe, expect, it } from "vitest";
import { fireEvent, screen } from "@testing-library/react";

import type {
  AgentDecisionEventData,
  AgentDecisionRecord,
  AgentGraphStatus,
} from "@/lib/types";
import { useAgentsStore } from "@/store/useAgentsStore";
import { renderWithProviders } from "@/test/render";

import { AgentsView } from "./agents-view";

function graphStatus(overrides: Partial<AgentGraphStatus> = {}): AgentGraphStatus {
  return {
    available: true,
    engine: "langgraph",
    graph_version: "s22-1.0.0",
    llm_enabled: false,
    nodes: [
      "observe",
      "forecast",
      "irrigation_agent",
      "climate_agent",
      "crop_agent",
      "soil_agent",
      "arbiter",
      "safety",
      "act",
      "explain",
      "log",
    ],
    state_schema: "GraphStateModel",
    execution: { status: "idle", active_cycle_id: null, active_node: null },
    latest: null,
    counts: { completed: 1 },
    total: 1,
    history_available: true,
    event: "decision",
    isolation: {
      simulation_only_actuation: true,
      production_mqtt_access: false,
      agents_have_actuator_handle: false,
    },
    ...overrides,
  };
}

function decision(overrides: Partial<AgentDecisionRecord> = {}): AgentDecisionRecord {
  return {
    cycle_id: "dec-1234",
    trigger: "manual",
    status: "completed",
    started_at: 1767225600,
    observed_at: 1767225600,
    finished_at: 1767225601,
    duration_ms: 42,
    active_node: "log",
    mode: "AUTO",
    provenance: "SIMULATED",
    snapshot_ref: "sha256:abc",
    world: null,
    resource: { available: true, volume_l: 400, capacity_l: 500 },
    forecast: { farm_forecast_count: 0 },
    policy: { mode: "AUTO" },
    urgency: { count: 1 },
    proposals: [
      {
        agent: "irrigation",
        target_type: "farm",
        target_id: "farm_a",
        proposal_type: "irrigation",
        proposed_values: { request_l: 25, urgency: 0.87, band: "critical", moisture_pct: 22 },
        reason_codes: ["critical", "ttc_2.0h"],
        evidence: { moisture: { quality: "valid" } },
        forecast_refs: { status: "ok" },
        evidence_quality: "valid",
        provenance: "SIMULATED",
        timestamp: 1767225600,
        status: "valid",
        validation_errors: [],
      },
      {
        agent: "crop",
        target_type: "system",
        target_id: "crop",
        proposal_type: "crop_advisory",
        proposed_values: {},
        reason_codes: ["CROP_AGENT_NOT_CONFIGURED"],
        evidence: { knowledge_base_available: false },
        forecast_refs: {},
        evidence_quality: "unavailable",
        provenance: "SIMULATED",
        timestamp: 1767225600,
        status: "unavailable",
        validation_errors: [],
      },
    ],
    plan: {
      plan_id: "alloc-1",
      status: "PREVIEW",
      allocator_version: "1.0.0",
      constraints: [],
      summary: { allocated_count: 1, total_allocated_l: 25 },
      consumers: [
        {
          node_id: "farm_a",
          allocated: true,
          eligible: true,
          reason: "allocated",
          detail: null,
          allocated_litres: 25,
          requested_litres: 25,
        },
      ],
    },
    safety: {
      status: "EVALUATED",
      gateway: "S-14 SafetyService.authorize",
      counts: { proposed: 1, allowed: 1, clamped: 0, blocked: 0, dispatch_eligible: 1 },
      evaluations: [
        {
          cmd_id: "cmd-1",
          node_id: "farm_a",
          safety_outcome: "ALLOW",
          failed_rule_ids: [],
          reason_codes: ["RESERVOIR_LEVEL_SAFE"],
          control_allowed: true,
          control_code: null,
        },
      ],
    },
    commands: [
      {
        cmd_id: "cmd-1",
        node_id: "farm_a",
        command: "on",
        lifecycle_status: "SIMULATED_DISPATCHED",
        dispatched: true,
        confirmed_complete: false,
        last_ack_state: "received",
        dispatch_attempts: 1,
        retry_count: 0,
        simulation_only: true,
        execution_status: "SIMULATED",
        failure_reason: null,
      },
    ],
    explanation: {
      source: "deterministic_template",
      llm_enabled: false,
      system: "Decision cycle dec-1234 produced an S-11 allocation preview.",
      farms: [{ node_id: "farm_a", text: "farm_a: allocated 25 L; reason allocated." }],
      safety: [],
      context: { mode: "AUTO" },
    },
    advice: {
      source: "deterministic_template",
      items: [{ type: "irrigation_proposal", target_id: "farm_a", status: "proposal_only" }],
      note: "Advisory only. Not an executed command.",
    },
    node_results: [
      { node: "observe", status: "ok", started_at: 1, duration_ms: 1, summary: { farm_count: 2 } },
      { node: "log", status: "ok", started_at: 2, duration_ms: 1, summary: { persisted: true } },
    ],
    errors: [],
    ...overrides,
  };
}

beforeEach(() => {
  useAgentsStore.getState().reset();
});

describe("AgentsView", () => {
  it("shows graph status, proposals, allocator, safety, commands and explanation distinctly", () => {
    const record = decision();
    useAgentsStore.setState({
      phase: "ready",
      status: graphStatus({ latest: { cycle_id: record.cycle_id, status: "completed" } }),
      decisions: [{ cycle_id: record.cycle_id, status: "completed", mode: "AUTO", duration_ms: 42 }],
      total: 1,
      selected: record,
    });

    renderWithProviders(<AgentsView />);

    expect(screen.getByText(/langgraph/i)).toBeInTheDocument();
    expect(screen.getByText(/LLM disabled/i)).toBeInTheDocument();
    expect(screen.getAllByText(/dec-1234/).length).toBeGreaterThan(0);
    expect(screen.getByText("Allocation is a deterministic preview from the real S-11 allocator. It is not executed until the safety and act nodes approve a simulated command.")).toBeInTheDocument();
    expect(screen.getByText("Every ON request passes the authoritative S-14 gateway. Blocked and clamped outcomes are preserved; unknown inputs fail closed.")).toBeInTheDocument();
    expect(screen.getByText("Dispatch is not confirmed completion. A command is complete only after a done acknowledgement; no production MQTT or hardware control is used.")).toBeInTheDocument();
    expect(screen.getByText("Proposals are advisory inputs only. They are not approved decisions and not executed commands.")).toBeInTheDocument();
    expect(screen.getByTestId("proposal-irrigation-farm_a")).toBeInTheDocument();
    expect(screen.getByTestId("proposal-crop-crop")).toBeInTheDocument();
    expect(screen.getByText("CROP_AGENT_NOT_CONFIGURED")).toBeInTheDocument();
    expect(screen.getAllByText("Proposal only — not a command").length).toBeGreaterThan(0);
    // Dispatched command is not presented as confirmed completion.
    expect(screen.getByText("SIMULATED_DISPATCHED")).toBeInTheDocument();
    expect(screen.getAllByText("No").length).toBeGreaterThan(0);
  });

  it("opens expandable node input/output details and reacts to progress events", () => {
    useAgentsStore.setState({
      phase: "ready",
      status: graphStatus(),
      decisions: [],
      selected: decision(),
    });
    renderWithProviders(<AgentsView />);

    fireEvent.click(screen.getByTestId("node-arbiter"));
    expect(screen.getByText(/Graph state used\/produced by this node/i)).toBeInTheDocument();
    expect(screen.getByTestId("node-detail").textContent).toContain("arbiter");

    useAgentsStore.getState().applyDecisionEvent({
      cycle_id: "dec-live",
      status: "running",
      active_node: "safety",
      timestamp: 1767225700,
      node: "safety",
      node_result: {
        node: "safety",
        status: "ok",
        started_at: 1,
        duration_ms: 2,
        summary: { proposed: 1 },
      },
    });
    const state = useAgentsStore.getState();
    expect(state.live?.active_node).toBe("safety");
    expect(state.status?.execution.status).toBe("running");
    expect(state.live?.node_results.length).toBe(1);
  });

  it("shows Climate Agent weather insights, evidence, recommendation and weather contribution separately", () => {
    const now = Math.floor(Date.now() / 1000);
    const record = decision({
      proposals: [
        {
          agent: "climate",
          target_type: "system",
          target_id: "system",
          proposal_type: "rainfall_opportunity",
          proposed_values: { rain_probability_pct: 78, expected_precipitation_mm: 4.2 },
          reason_codes: ["rain_expected_6h", "advisory_only_no_command"],
          evidence: {
            insight_ids: ["wi-rain-1"],
            insights: [
              {
                id: "wi-rain-1",
                type: "rainfall_opportunity",
                severity: "medium",
                summary: "Rainfall is forecast within the next six hours.",
              },
            ],
            weather_evidence: { max_probability_pct: 78, expected_precipitation_mm: 4.2 },
            units: { max_probability_pct: "%", expected_precipitation_mm: "mm" },
            source: "Simulator (rain_forecast)",
            provider: "simulator",
            provenance: "SIMULATED",
            simulated: true,
            freshness: { status: "LIVE", data_state: "simulated", forecast_created_at: now },
            valid_until: now + 3600,
            advisory_only: true,
            issues_command: false,
            changes_allocation: false,
            bypasses_safety: false,
          },
          forecast_refs: { weather: { insight_ids: ["wi-rain-1"] } },
          evidence_quality: "valid",
          provenance: "SIMULATED",
          timestamp: now,
          status: "valid",
          recommendation: "Consider the upcoming rainfall window when reviewing irrigation needs. This is advisory only; it does not start irrigation.",
          validation_errors: [],
        },
        {
          agent: "climate",
          target_type: "farm",
          target_id: "farm_a",
          proposal_type: "heat_water_demand",
          proposed_values: { air_temperature_c: 41 },
          reason_codes: ["heat_threshold_exceeded"],
          evidence: {
            insight_ids: ["wi-heat-1"],
            insights: [{ id: "wi-heat-1", type: "heat_conditions", severity: "high" }],
            weather_evidence: { max_temperature_c: 41, threshold_temperature_c: 35 },
            units: { max_temperature_c: "°C" },
            source: "Simulator (heatwave)",
            provider: "simulator",
            provenance: "SIMULATED",
            simulated: true,
            freshness: { status: "LIVE", data_state: "simulated" },
            farm_context: { soil_moisture_pct: 42, configured_target_pct: 60 },
          },
          forecast_refs: {},
          evidence_quality: "valid",
          provenance: "SIMULATED",
          timestamp: now,
          status: "valid",
          recommendation: "Farm farm_a has soil moisture below target during forecast heat. This is supporting context, not measured evapotranspiration.",
          validation_errors: [],
        },
        {
          agent: "climate",
          target_type: "system",
          target_id: "system",
          proposal_type: "weather_uncertain",
          proposed_values: {},
          reason_codes: ["WEATHER_INTELLIGENCE_UNAVAILABLE", "FORECAST_STALE"],
          evidence: {
            provider_issue: { type: "forecast_stale", is_weather_risk: false },
            source: "Open-Meteo",
            provider: "open-meteo",
            simulated: false,
            provenance: "STALE",
            freshness: { status: "STALE", data_state: "stale" },
          },
          forecast_refs: {},
          evidence_quality: "unavailable",
          provenance: "SIMULATED",
          timestamp: now,
          status: "unavailable",
          recommendation: "Weather intelligence is unavailable or stale; no weather-based recommendation is made.",
          validation_errors: [],
        },
      ],
      explanation: {
        source: "deterministic_template",
        llm_enabled: false,
        system: "Decision cycle dec-1234 completed.",
        farms: [],
        safety: [],
        context: {
          mode: "AUTO",
          weather_intelligence: {
            available: true,
            status: "available",
            source: "Simulator (rain_forecast)",
            provenance: "SIMULATED",
            simulated: true,
            rainfall_outlook: "forecast",
            active_insights: [
              { id: "wi-rain-1", type: "rainfall_opportunity", severity: "medium" },
            ],
          },
          weather_adjustment: { status: "not_applicable" },
        },
      },
    });
    useAgentsStore.setState({
      phase: "ready",
      status: graphStatus(),
      decisions: [],
      selected: record,
    });
    renderWithProviders(<AgentsView />);

    expect(screen.getByTestId("climate-insights-card")).toBeInTheDocument();
    expect(screen.getByText("Climate Agent insights")).toBeInTheDocument();
    expect(screen.getByTestId("climate-insight-rainfall_opportunity-system")).toHaveTextContent(
      "Consider the upcoming rainfall window when reviewing irrigation needs.",
    );
    expect(screen.getByTestId("climate-insight-rainfall_opportunity-system")).toHaveTextContent(
      "max_probability_pct",
    );
    expect(screen.getByTestId("climate-insight-rainfall_opportunity-system")).toHaveTextContent(
      "Simulator (rain_forecast)",
    );
    expect(screen.getByTestId("climate-insight-heat_water_demand-farm_a")).toHaveTextContent(
      "Farm farm_a",
    );
    expect(screen.getByTestId("climate-insight-weather_uncertain-system")).toHaveTextContent(
      "no weather-based recommendation is made",
    );
    expect(screen.getByTestId("weather-contribution")).toBeInTheDocument();
    expect(screen.getByTestId("weather-contribution")).toHaveTextContent(
      "did not change an S-11 allocation or start irrigation",
    );
    expect(screen.getByTestId("weather-contribution")).toHaveTextContent("not_applicable");
    expect(screen.getByTestId("weather-contribution")).toHaveTextContent("rainfall_opportunity (medium)");
  });

  it("stores completed decision events and advice events without mutating proposals into commands", () => {
    const completed = decision({ cycle_id: "dec-event" });
    useAgentsStore.setState({ phase: "ready", status: graphStatus() });
    const completedEvent = {
      ...(completed as unknown as Record<string, unknown>),
      timestamp: 1767225700,
    } as unknown as AgentDecisionEventData;
    useAgentsStore.getState().applyDecisionEvent(completedEvent);
    const after = useAgentsStore.getState();
    expect(after.selected?.cycle_id).toBe("dec-event");
    expect(after.decisions[0].cycle_id).toBe("dec-event");
    expect(after.status?.execution.status).toBe("idle");

    useAgentsStore.getState().applyAdviceEvent({
      cycle_id: "dec-event",
      advice: { source: "deterministic_template", items: [{ type: "irrigation_proposal" }] },
      status: "completed",
    });
    expect(useAgentsStore.getState().lastAdvice?.advice.items.length).toBe(1);
  });
});
