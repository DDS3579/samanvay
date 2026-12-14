import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";
import {
  insufficientNode,
  reservedNode,
  urgencyNode,
  urgencyPayload,
} from "@/test/urgency";
import { useUrgencyStore } from "@/store/useUrgencyStore";

import { UrgencyDetail } from "./urgency-detail";
import { UrgencyList } from "./urgency-list";
import { UrgencySummary } from "./urgency-summary";

function load(nodes = [urgencyNode(), insufficientNode(), reservedNode("farm_c")]) {
  useUrgencyStore.getState().applyUrgency(urgencyPayload(nodes));
}

afterEach(() => {
  useUrgencyStore.getState().reset();
});

describe("urgency list", () => {
  it("shows a valid score and band, and never shows a zero for unavailable data", () => {
    load();
    renderWithProviders(<UrgencyList />);

    expect(screen.getByText("0.58")).toBeInTheDocument();
    expect(screen.getByText("Moderate urgency")).toBeInTheDocument();
    expect(screen.getByText("Insufficient data")).toBeInTheDocument();
    expect(screen.queryByText("0.00")).not.toBeInTheDocument();
    expect(screen.getByText(/No moisture reading exists/)).toBeInTheDocument();
  });

  it("labels reserved slots as not scored", () => {
    load();
    renderWithProviders(<UrgencyList />);
    expect(screen.getByText("Reserved slot")).toBeInTheDocument();
    expect(screen.getByText(/Not deployed, so it is not scored/)).toBeInTheDocument();
  });

  it("shows an honest empty state when the endpoint returns no records", () => {
    useUrgencyStore.getState().applyUrgency(urgencyPayload([]));
    renderWithProviders(<UrgencyList />);
    expect(screen.getByText(/No urgency record was returned/)).toBeInTheDocument();
  });
});

describe("urgency summary", () => {
  it("names the farm with the highest valid score only", () => {
    load([
      urgencyNode({ node_id: "farm_a", score: 0.31, band: "low" }),
      urgencyNode({ node_id: "farm_b", score: 0.74, band: "high" }),
      reservedNode("farm_c"),
    ]);
    renderWithProviders(<UrgencySummary />);

    expect(screen.getByText(/Farm B has the highest calculated urgency/)).toBeInTheDocument();
    expect(screen.getByText("0.74")).toBeInTheDocument();
    expect(screen.getByText("High urgency")).toBeInTheDocument();
    expect(screen.getByText(/not a watering command/)).toBeInTheDocument();
  });

  it("uses the insufficient-data state when no farm has a valid score", () => {
    load([insufficientNode(), reservedNode("farm_c")]);
    renderWithProviders(<UrgencySummary />);

    expect(
      screen.getByText("No active farm has a valid urgency score."),
    ).toBeInTheDocument();
    expect(screen.queryByText("0.00")).not.toBeInTheDocument();
  });
});

describe("urgency detail", () => {
  it("shows every component, the TTC fallback method and the rain state", () => {
    renderWithProviders(<UrgencyDetail node={urgencyNode()} />);

    expect(screen.getByText("Moisture gap")).toBeInTheDocument();
    expect(screen.getByText("Time to critical")).toBeInTheDocument();
    expect(screen.getByText("Crop sensitivity")).toBeInTheDocument();
    expect(screen.getByText("Time since watering")).toBeInTheDocument();
    expect(screen.getByText(/Method: linear_30m_fallback/)).toBeInTheDocument();
    expect(screen.getByText(/3 valid readings/)).toBeInTheDocument();
    expect(screen.getByText(/Slope -6.00 percentage_points_per_hour/)).toBeInTheDocument();
    expect(screen.getByText(/Target 60 % · Wilt 25 % · Critical 25 %/)).toBeInTheDocument();
    expect(
      screen.getByText(/No trustworthy rain-probability source is available/),
    ).toBeInTheDocument();
  });

  it("marks unavailable components and their reasons", () => {
    renderWithProviders(<UrgencyDetail node={insufficientNode()} />);

    expect(screen.getByText("Insufficient data")).toBeInTheDocument();
    expect(screen.getAllByText("Unavailable").length).toBeGreaterThan(0);
    expect(screen.getByText(/No moisture reading exists/)).toBeInTheDocument();
    expect(screen.getByText(/No verified watering completion is stored/)).toBeInTheDocument();
    expect(screen.queryByText("0.00")).not.toBeInTheDocument();
  });

  it("explains an applied rain discount", () => {
    const node = urgencyNode({
      rain: {
        available: true,
        applied: true,
        reason: null,
        probability_pct: 80,
        source: "forecast:test",
        observed_at: 100,
        discount: { probability_pct: 60, factor: 0.5, margin_pct: 10 },
        probability_condition_met: true,
        moisture_condition_met: true,
        score_before: 0.58,
        score_after: 0.29,
      },
    });
    renderWithProviders(<UrgencyDetail node={node} />);
    expect(screen.getByText(/Applied: rain probability 80%/)).toBeInTheDocument();
  });
});
