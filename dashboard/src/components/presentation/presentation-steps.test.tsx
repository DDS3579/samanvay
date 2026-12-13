import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { BenchmarkStep } from "@/components/presentation/benchmark-step";
import { DecisionStep } from "@/components/presentation/decision-step";
import { PresentationFlow } from "@/components/presentation/presentation-flow";
import { TryStep } from "@/components/presentation/try-step";
import { usePresentationStore } from "@/store/usePresentationStore";
import { useUiStore } from "@/store/useUiStore";
import { useWorldStore } from "@/store/useWorldStore";
import { NOW, worldSnapshot } from "@/test/fixtures";
import { renderWithProviders } from "@/test/render";

describe("presentation steps", () => {
  beforeEach(() => {
    useWorldStore.getState().reset();
    usePresentationStore.getState().reset();
    useUiStore.setState({ view: "operator", lang: "en" });
  });

  it("shows an honest waiting state for the decision step", () => {
    renderWithProviders(<DecisionStep />);

    const block = document.querySelector("[data-decision-state]");
    expect(block).toHaveAttribute("data-decision-state", "waiting");
    expect(screen.getByText(/no decision to show yet\./i)).toBeInTheDocument();
    expect(screen.queryByText(/%|hectare|litre/i)).toBeNull();
  });

  it("keeps the waiting state when a decision is flagged available but has no data", () => {
    useWorldStore.getState().applySnapshot(
      worldSnapshot({
        timestamp: NOW,
        intelligence: {
          decision: { available: true, reason: null },
          forecast: { available: false, reason: "not_implemented" },
          urgency: { available: false, reason: "not_implemented" },
          alerts: { available: false, reason: "not_implemented" },
        },
      }),
    );

    renderWithProviders(<DecisionStep />);

    expect(screen.getByText(/no saved decision layout/i)).toBeInTheDocument();
    expect(screen.getByText("What happened?")).toBeInTheDocument();
  });

  it("shows an honest upcoming state for benchmarks with no chart", () => {
    renderWithProviders(<BenchmarkStep />);

    expect(document.querySelector("[data-benchmark-state='unavailable']")).not.toBeNull();
    expect(screen.getByText(/nothing is shown yet to avoid inventing numbers/i)).toBeInTheDocument();
    expect(document.querySelector("svg[role='img'], canvas")).toBeNull();
  });

  it("renders no action button on the Try It step", () => {
    renderWithProviders(<TryStep />);

    expect(screen.getByText(/hands-on demonstration is not enabled/i)).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("renders the attract screen with the tagline and one primary action", () => {
    renderWithProviders(<PresentationFlow />);

    expect(screen.getByText(/one shared resource\. multiple competing needs\./i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /begin demonstration/i })).toBeInTheDocument();
    expect(screen.queryByText(/^\d+(\.\d+)?\s*%$/)).toBeNull();
  });

  it("does not render the Emergency Stop in the Presentation View", () => {
    renderWithProviders(<PresentationFlow />);

    expect(screen.queryByRole("button", { name: /not connected yet/i })).toBeNull();
    expect(screen.queryByText(/emergency stop/i)).toBeNull();
  });

  it("moves through the steps and restarts to attract", async () => {
    const user = userEvent.setup();
    renderWithProviders(<PresentationFlow />);

    await user.click(screen.getByRole("button", { name: /begin demonstration/i }));
    expect(usePresentationStore.getState().step).toBe("status");
    expect(screen.getByText(/what samanvay can see right now/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^next$/i }));
    await user.click(screen.getByRole("button", { name: /^next$/i }));
    expect(usePresentationStore.getState().step).toBe("benchmark");

    await user.click(screen.getByRole("button", { name: /^restart$/i }));
    expect(usePresentationStore.getState().step).toBe("attract");
    expect(screen.getByRole("button", { name: /begin demonstration/i })).toBeInTheDocument();
  });

  it("shows the connected state honestly when no data has arrived", () => {
    renderWithProviders(<PresentationFlow />);

    expect(screen.getByText("Not connected")).toBeInTheDocument();
  });
});
