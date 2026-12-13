import { screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { NodeHealthList } from "@/components/farms/node-health-list";
import type { NodeHealthRecord, NodeStatusResponse } from "@/lib/types";
import { renderWithProviders } from "@/test/render";

const BASE = "http://127.0.0.1:8000";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function node(overrides: Partial<NodeHealthRecord>): NodeHealthRecord {
  return {
    node_id: "farm_a",
    node_type: "farm",
    deployment_status: "active",
    connection_state: "online",
    health: "healthy",
    last_contact_at: 1_797_060_000,
    last_telemetry_at: 1_797_060_000,
    last_status_at: 1_797_059_990,
    telemetry_age_seconds: 3,
    telemetry_freshness: "fresh",
    firmware_version: "1.0.0",
    ip: "192.168.101.5",
    rssi: -61,
    uptime_s: 100,
    last_seq: 10,
    metric_quality: { ok: 4 },
    worst_quality: null,
    calibrated_metric_count: 1,
    open_alert: null,
    reasons: [],
    provenance: "real",
    freshness_threshold_s: 60,
    ...overrides,
  };
}

const STATUS: NodeStatusResponse = {
  count: 4,
  checked_at: 1_797_060_000,
  freshness_threshold_s: 60,
  nodes: [
    node({}),
    node({
      node_id: "farm_b",
      health: "attention",
      metric_quality: { ok: 3, missing: 1 },
      worst_quality: "missing",
      open_alert: "sensor_fault",
    }),
    node({
      node_id: "reservoir",
      node_type: "reservoir",
      health: "offline",
      connection_state: "offline",
      telemetry_freshness: "stale",
      last_telemetry_at: 1_797_059_000,
      telemetry_age_seconds: 300,
    }),
    node({
      node_id: "farm_c",
      health: "reserved",
      deployment_status: "reserved",
      connection_state: "unknown",
      last_telemetry_at: null,
      last_status_at: null,
      telemetry_freshness: "unknown",
      firmware_version: null,
      calibrated_metric_count: 0,
      metric_quality: {},
    }),
  ],
};

describe("NodeHealthList", () => {
  beforeEach(() => {
    vi.stubEnv("NEXT_PUBLIC_BACKEND_URL", BASE);
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("shows connectivity, freshness and quality as separate facts", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(STATUS)));
    renderWithProviders(<NodeHealthList />);

    expect(await screen.findByText("farm_a")).toBeInTheDocument();
    expect(screen.getByText("Healthy")).toBeInTheDocument();
    expect(screen.getByText(/missing ×1/)).toBeInTheDocument();
    expect(screen.getByText(/Open alert: Sensor fault/)).toBeInTheDocument();
    expect(screen.getByText("Attention")).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();
    expect(screen.getByText("Not Deployed")).toBeInTheDocument();
  });

  it("keeps a reserved node distinct from an offline one", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(STATUS)));
    const { container } = renderWithProviders(<NodeHealthList />);

    await screen.findByText("farm_c");
    const reserved = container.querySelector('[data-health="reserved"]');
    expect(reserved).not.toBeNull();
    expect(reserved?.textContent).toContain("Not Deployed");
  });

  it("reports a failed fetch instead of an all-clear", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse({ error: "boom", code: "INTERNAL" }, 500)),
    );
    renderWithProviders(<NodeHealthList />);

    expect(await screen.findByText("Node health could not be loaded.")).toBeInTheDocument();
  });
});
